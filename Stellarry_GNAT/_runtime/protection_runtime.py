from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path


MAGIC = b"SGNV1\0"


def _safe_extract(archive: zipfile.ZipFile, target: Path) -> None:
    root = target.resolve()
    for member in archive.infolist():
        output = (root / member.filename).resolve()
        if output != root and root not in output.parents:
            raise RuntimeError("受保护资源路径无效")
    archive.extractall(root)


def prepare_payload() -> None:
    """Unlock the authenticated release resource vault when present."""
    root = Path(__file__).resolve().parents[2]
    vault = root / "protected_payload.bin"
    if not vault.is_file():
        return
    marker = root / ".protected_payload.ready"
    if marker.is_file():
        return
    payload = vault.read_bytes()
    if not payload.startswith(MAGIC) or len(payload) < len(MAGIC) + 12 + 16:
        raise RuntimeError("受保护资源仓损坏")
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from .protection_key import key_material

    offset = len(MAGIC)
    nonce = payload[offset:offset + 12]
    ciphertext = payload[offset + 12:]
    plain = AESGCM(key_material()).decrypt(nonce, ciphertext, MAGIC)
    with zipfile.ZipFile(io.BytesIO(plain), "r") as archive:
        _safe_extract(archive, root)
    marker.write_text(str(os.getpid()), encoding="ascii")
