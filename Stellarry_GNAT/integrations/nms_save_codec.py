from __future__ import annotations

"""Small, dependency-light codec for a private No Man's Sky Steam save slot.

The implementation follows the open-source libNOM.io streaming-save and Steam
manifest algorithms.  It intentionally operates on explicit file paths only;
nothing in this module searches for or edits a player's real save directory.
"""

import json
import os
import re
import struct
import tempfile
import time
from functools import lru_cache
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import lz4.block


STREAM_MAGIC = b"\xE5\xA1\xED\xFE"
STREAM_HEADER = struct.Struct("<4sIII")
CHUNK_SIZE = 0x80000
META_HEADER = 0xEEEEEEBE
META_LENGTHS = frozenset((0x68, 0x168, 0x180, 0x1B0))
META_KEY_TAIL = struct.unpack("<4I", b"NAESEVADNAYRTNRG")[1:]
UINT_MASK = 0xFFFFFFFF
HASHED_TECHNOLOGY_PATH = Path(__file__).resolve().parents[2] / "data" / "hashed_technology.bin"

# Current MBINCompiler mapping used by v6.45.  Keeping the paths in their
# obfuscated form also means that rewriting a location does not reserialize or
# rename unrelated save fields.
KEY_PLAYER_STATE = "6f="
KEY_SPAWN_STATE = "rnc"
KEY_BASE_CONTEXT = "vLc"
KEY_EXPEDITION_CONTEXT = "2YS"
KEY_UNIVERSE_ADDRESS = "yhJ"
KEY_REALITY_INDEX = "Iis"
KEY_GALACTIC_ADDRESS = "oZw"
KEY_PLANET_INDEX = "jsv"
KEY_SYSTEM_INDEX = "vby"
KEY_VOXEL_X = "dZj"
KEY_VOXEL_Y = "IyE"
KEY_VOXEL_Z = "uXE"
KEY_PLAYER_POSITION = "mEH"
KEY_LAST_KNOWN_PLAYER_STATE = "jk4"
KEY_PLAYER_TRANSFORM_AT = "l2U"


class SaveCodecError(RuntimeError):
    pass


@dataclass(frozen=True)
class GalacticAddress:
    reality_index: int
    voxel_x: int
    voxel_y: int
    voxel_z: int
    solar_system_index: int
    planet_index: int


@dataclass(frozen=True)
class SteamMeta:
    plain: bytes
    storage_slot: int


def _u32(value: int) -> int:
    return value & UINT_MASK


def _rotl32(value: int, bits: int) -> int:
    return _u32((value << bits) | (value >> (32 - bits)))


def _meta_key(storage_slot: int) -> tuple[int, int, int, int]:
    first = _u32(_u32(_rotl32(storage_slot ^ 0x1422CB8C, 13) * 5) + 0xE6546B64)
    return (first, *META_KEY_TAIL)


def _decrypt_meta_words(data: bytes, storage_slot: int) -> bytes:
    if len(data) % 4:
        raise SaveCodecError("Steam manifest length is not uint32 aligned")
    words = list(struct.unpack(f"<{len(data) // 4}I", data))
    key = _meta_key(storage_slot)
    iterations = 8 if len(data) == 0x68 else 6
    last = len(words) - 1
    total = _u32(iterations * 0x9E3779B9)
    for _ in range(iterations):
        current = words[0]
        key_index = (total >> 2) & 3
        for index in range(last, 0, -1):
            previous = words[index - 1]
            mix = _u32(
                _u32(((current >> 3) ^ _u32(previous << 4)) +
                     (_u32(current * 4) ^ (previous >> 5)))
                ^ _u32((previous ^ key[(index & 3) ^ key_index]) + (current ^ total))
            )
            words[index] = _u32(words[index] - mix)
            current = words[index]
        mix = _u32(
            _u32(((current >> 3) ^ _u32(words[last] << 4)) +
                 (_u32(current * 4) ^ (words[last] >> 5)))
            ^ _u32((words[last] ^ key[key_index]) + (current ^ total))
        )
        words[0] = _u32(words[0] - mix)
        total = _u32(total + 0x61C88647)
    return struct.pack(f"<{len(words)}I", *words)


def _encrypt_meta_words(plain: bytes, storage_slot: int) -> bytes:
    if len(plain) % 4:
        raise SaveCodecError("Steam manifest length is not uint32 aligned")
    words = list(struct.unpack(f"<{len(plain) // 4}I", plain))
    key = _meta_key(storage_slot)
    iterations = 8 if len(plain) == 0x68 else 6
    last = len(words) - 1
    current = 0
    total = 0
    for _ in range(iterations):
        total = _u32(total + 0x9E3779B9)
        key_index = (total >> 2) & 3
        for index in range(last):
            following = words[index + 1]
            mix = _u32(
                _u32(((following >> 3) ^ _u32(current << 4)) +
                     (_u32(following * 4) ^ (current >> 5)))
                ^ _u32((current ^ key[(index & 3) ^ key_index]) + (following ^ total))
            )
            words[index] = _u32(words[index] + mix)
            current = words[index]
        mix = _u32(
            _u32(((words[0] >> 3) ^ _u32(current << 4)) +
                 (_u32(words[0] * 4) ^ (current >> 5)))
            ^ _u32((current ^ key[(last & 3) ^ key_index]) + (words[0] ^ total))
        )
        words[last] = _u32(words[last] + mix)
        current = words[last]
    return struct.pack(f"<{len(words)}I", *words)


def decrypt_steam_meta(data: bytes, preferred_slot: int | None = None) -> SteamMeta:
    if len(data) not in META_LENGTHS:
        raise SaveCodecError(f"Unsupported Steam manifest length: {len(data)}")
    slots = list(range(2, 32))
    if preferred_slot in slots:
        slots.remove(preferred_slot)
        slots.insert(0, preferred_slot)
    for slot in slots:
        plain = _decrypt_meta_words(data, slot)
        if struct.unpack_from("<I", plain)[0] == META_HEADER:
            return SteamMeta(plain=plain, storage_slot=slot)
    raise SaveCodecError("Could not decrypt Steam manifest with any player slot key")


def decompress_save(data: bytes) -> bytes:
    if not data.startswith(STREAM_MAGIC):
        return data
    output = bytearray()
    offset = 0
    while offset < len(data):
        if len(data) - offset < STREAM_HEADER.size:
            raise SaveCodecError("Truncated save chunk header")
        magic, compressed_size, plain_size, reserved = STREAM_HEADER.unpack_from(data, offset)
        if magic != STREAM_MAGIC or reserved != 0:
            raise SaveCodecError(f"Invalid save chunk header at offset {offset}")
        offset += STREAM_HEADER.size
        end = offset + compressed_size
        if end > len(data):
            raise SaveCodecError("Truncated compressed save chunk")
        try:
            chunk = lz4.block.decompress(data[offset:end], uncompressed_size=plain_size)
        except lz4.block.LZ4BlockError as exc:
            raise SaveCodecError(f"Invalid LZ4 save chunk at offset {offset}") from exc
        if len(chunk) != plain_size:
            raise SaveCodecError("LZ4 save chunk has an unexpected decompressed length")
        output.extend(chunk)
        offset = end
    return bytes(output)


def compress_save(plain: bytes) -> bytes:
    output = bytearray()
    for offset in range(0, len(plain), CHUNK_SIZE):
        chunk = plain[offset:offset + CHUNK_SIZE]
        compressed = lz4.block.compress(chunk, mode="default", store_size=False)
        output.extend(STREAM_HEADER.pack(STREAM_MAGIC, len(compressed), len(chunk), 0))
        output.extend(compressed)
    return bytes(output)


@lru_cache(maxsize=1)
def _hashed_identifier_pairs() -> tuple[tuple[bytes, bytes], ...]:
    try:
        resource = HASHED_TECHNOLOGY_PATH.read_bytes()
    except OSError as exc:
        raise SaveCodecError(f"Missing hashed identifier map: {HASHED_TECHNOLOGY_PATH}") from exc
    pairs: list[tuple[bytes, bytes]] = []
    for item in resource.split(b"\x00"):
        if not item:
            continue
        raw = b"^" + item + b"#"
        escaped = b"^" + item.hex().upper().encode("ascii") + b"#"
        pairs.append((raw, escaped))
    return tuple(pairs)


@lru_cache(maxsize=2)
def _identifier_pattern(reverse: bool) -> tuple[re.Pattern[bytes], dict[bytes, bytes]]:
    pairs = _hashed_identifier_pairs()
    replacements = {(escaped if reverse else raw): (raw if reverse else escaped)
                    for raw, escaped in pairs}
    # Longest first makes the rule deterministic if a future mapping contains
    # an identifier that is a prefix of another identifier.
    pattern = re.compile(b"|".join(re.escape(key) for key in
                                   sorted(replacements, key=len, reverse=True)))
    return pattern, replacements


def _replace_hashed_identifiers(data: bytes, reverse: bool) -> bytes:
    pattern, replacements = _identifier_pattern(reverse)
    return pattern.sub(lambda match: replacements[match.group(0)], data)


def escape_hashed_identifiers(data: bytes) -> bytes:
    return _replace_hashed_identifiers(data, False)


def unescape_hashed_identifiers(data: bytes) -> bytes:
    return _replace_hashed_identifiers(data, True)


def parse_save_json(plain: bytes) -> dict[str, Any]:
    payload = escape_hashed_identifiers(plain.rstrip(b"\x00"))
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SaveCodecError("Save contains invalid UTF-8 after hashed identifier conversion") from exc
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SaveCodecError("Decompressed save is not valid JSON") from exc
    if not isinstance(value, dict):
        raise SaveCodecError("Save JSON root is not an object")
    return value


def serialize_save_json(value: dict[str, Any]) -> bytes:
    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return unescape_hashed_identifiers(encoded) + b"\x00"


def portal_to_galactic_address(portal: str, galaxy_index: int) -> GalacticAddress:
    normalized = re.sub(r"[^0-9A-Fa-f]", "", portal).upper()
    if len(normalized) != 12:
        raise ValueError("Portal address must contain exactly 12 hexadecimal glyphs")
    planet_glyph = int(normalized[0], 16)
    if not 1 <= planet_glyph <= 6:
        raise ValueError("Portal planet glyph must be between 1 and 6")
    system = int(normalized[1:4], 16)
    raw_y = int(normalized[4:6], 16)
    raw_z = int(normalized[6:9], 16)
    raw_x = int(normalized[9:12], 16)

    def signed_bits(value: int, bits: int) -> int:
        sign = 1 << (bits - 1)
        return value - (1 << bits) if value & sign else value

    # GcGalacticAddressData serializes voxel members as signed integers;
    # portal glyphs display their fixed-width two's-complement representation.
    # For example BAE must be persisted as -0x452, not +0xBAE.
    # Portal glyphs are one-based while GcGalacticAddressData::PlanetIndex is
    # zero-based. A glyph of 1 therefore persists as PlanetIndex 0.
    return GalacticAddress(
        galaxy_index,
        signed_bits(raw_x, 12),
        signed_bits(raw_y, 8),
        signed_bits(raw_z, 12),
        system,
        planet_glyph - 1,
    )


def _address_dict(address: GalacticAddress) -> dict[str, Any]:
    return {
        KEY_REALITY_INDEX: address.reality_index,
        KEY_GALACTIC_ADDRESS: {
            KEY_VOXEL_X: address.voxel_x,
            KEY_VOXEL_Y: address.voxel_y,
            KEY_VOXEL_Z: address.voxel_z,
            KEY_SYSTEM_INDEX: address.solar_system_index,
            KEY_PLANET_INDEX: address.planet_index,
        },
    }


def set_universe_address(save: dict[str, Any], address: GalacticAddress) -> int:
    """Rewrite current-location objects and return how many were updated."""
    changed = 0
    replacement = _address_dict(address)
    contexts = [save]
    contexts.extend(
        value for key in (KEY_BASE_CONTEXT, KEY_EXPEDITION_CONTEXT)
        if isinstance((value := save.get(key)), dict)
    )
    for context in contexts:
        for root_key in (KEY_PLAYER_STATE, KEY_SPAWN_STATE):
            root = context.get(root_key)
            if not isinstance(root, dict):
                continue
            current = root.get(KEY_UNIVERSE_ADDRESS)
            if isinstance(current, dict):
                current.clear()
                current.update(json.loads(json.dumps(replacement)))
                changed += 1
    if not changed:
        raise SaveCodecError("No current UniverseAddress object was found in the save")
    return changed


def set_restore_player_position(
    save: dict[str, Any], position: tuple[float, float, float] | list[float]
) -> int:
    """Set the restore-point ground position and ordinary on-foot spawn mode.

    NMS keeps this value in ``GcSpawnStateData.PlayerPositionInSystem``.  The
    function intentionally does not invent a ship position or orientation.
    Those are separate native fields and remain byte-for-byte semantic values
    from the user's restore point.
    """
    if len(position) != 3:
        raise ValueError("Player position must contain exactly X, Y and Z")
    xyz = [float(component) for component in position]
    changed = 0
    contexts = [save]
    contexts.extend(
        value for key in (KEY_BASE_CONTEXT, KEY_EXPEDITION_CONTEXT)
        if isinstance((value := save.get(key)), dict)
    )
    for context in contexts:
        spawn = context.get(KEY_SPAWN_STATE)
        if not isinstance(spawn, dict):
            continue
        current = spawn.get(KEY_PLAYER_POSITION)
        if not isinstance(current, list) or len(current) < 3:
            continue
        w = float(current[3]) if len(current) >= 4 else 1.0
        spawn[KEY_PLAYER_POSITION] = [*xyz, w]
        # A ground destination must not retain a ship/interior spawn mode.
        # In particular CorvetteLanded uses the old vessel reference frame
        # instead of the newly supplied world-space player position.
        if KEY_LAST_KNOWN_PLAYER_STATE in spawn:
            spawn[KEY_LAST_KNOWN_PLAYER_STATE] = "OnFoot"
        changed += 1
    if not changed:
        raise SaveCodecError("No GcSpawnStateData.PlayerPositionInSystem was found")
    return changed


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def rewrite_private_slot(
    data_path: Path,
    meta_path: Path,
    portal: str,
    galaxy_index: int,
) -> GalacticAddress:
    """Atomically rewrite an explicitly supplied *private copy* of a save slot."""
    original_data = data_path.read_bytes()
    original_meta = meta_path.read_bytes()
    meta = decrypt_steam_meta(original_meta)
    save = parse_save_json(decompress_save(original_data))
    address = portal_to_galactic_address(portal, galaxy_index)
    set_universe_address(save, address)
    plain = serialize_save_json(save)
    packed = compress_save(plain)

    manifest = bytearray(meta.plain)
    struct.pack_into("<I", manifest, 56, len(plain))
    if len(manifest) >= 0x180:
        struct.pack_into("<I", manifest, 60, len(packed))
    if len(manifest) >= 0x168:
        struct.pack_into("<I", manifest, 356, int(time.time()))
    encrypted_meta = _encrypt_meta_words(bytes(manifest), meta.storage_slot)

    # Meta first mirrors the order used by libNOM.io.  Both files remain inside
    # the caller-selected validation directory.
    _atomic_write(meta_path, encrypted_meta)
    _atomic_write(data_path, packed)
    return address
