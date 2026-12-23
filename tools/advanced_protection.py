from __future__ import annotations

import argparse
import io
import os
import shutil
import zipfile
from pathlib import Path

import python_minifier
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


MAGIC = b"SGNV1\0"
RESOURCE_DIRS = ("web", "data", "native_runtime", "assets", "framework/scoring", "framework/filters", "framework/examples")
RELEASED_SCORING_FILES = frozenset({"V2.0.json"})
NATIVE_BUILD_SUFFIXES = {".obj", ".pdb", ".ilk", ".lib", ".exp"}
RUNTIME_PACKAGES = {"v645", "v179292", "adaptive_v7x_36c0"}
RUNTIME_FILES = {
    "surveyor_runtime.dll", "surveyor_host.exe",
    "entry_resolution.txt",
    "nms170671_planet_positions.enable", "nms170671_restore_reload.enable",
}
RUNTIME_ROOT_FILES = {
    "surveyor_runtime.dll", "surveyor_host.exe", "surveyor_occupancy.dll",
}


def include_runtime_file(path: Path, base: Path) -> bool:
    relative = path.relative_to(base)
    if len(relative.parts) == 1:
        return path.name in RUNTIME_ROOT_FILES
    return relative.parts[0] in RUNTIME_PACKAGES and path.name in RUNTIME_FILES


def copy_program(source: Path, stage: Path) -> None:
    for name in ("main.py", "web_ui.py", "runtime_entry.py"):
        shutil.copy2(source / "Stellarry_GNAT" / "desktop" / name, stage / name)
    shutil.copytree(source / "Stellarry_GNAT", stage / "Stellarry_GNAT")
    shutil.copy2(source / "assets" / "Stellarry_GNAT.ico", stage / "build_icon.ico")


def obfuscate_python(stage: Path) -> None:
    for path in sorted(stage.rglob("*.py")):
        if path.name == "protection_key.py":
            continue
        source = path.read_text(encoding="utf-8")
        protected = python_minifier.minify(
            source,
            filename=str(path),
            remove_literal_statements=True,
            remove_annotations=True,
            rename_locals=True,
            rename_globals=False,
            hoist_literals=True,
            remove_asserts=True,
        )
        path.write_text(protected + "\n", encoding="utf-8")


def make_vault(source: Path, stage: Path) -> None:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9,
                         strict_timestamps=False) as archive:
        for directory in RESOURCE_DIRS:
            base = source / directory
            for path in sorted(base.rglob("*")):
                if not path.is_file() or "build" in path.relative_to(base).parts or "source" in path.relative_to(base).parts:
                    continue
                if directory == "native_runtime" and not include_runtime_file(path, base):
                    continue
                if directory == "native_runtime" and path.suffix.lower() in NATIVE_BUILD_SUFFIXES:
                    continue
                if directory == "native_runtime" and path.name.startswith("nms170268_"):
                    continue
                if (directory == "framework/scoring"
                        and path.name not in RELEASED_SCORING_FILES):
                    continue
                archive.write(path, path.relative_to(source).as_posix())
    key = os.urandom(32)
    share = os.urandom(32)
    masked = bytes(left ^ right for left, right in zip(key, share))
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, stream.getvalue(), MAGIC)
    (stage / "protected_payload.bin").write_bytes(MAGIC + nonce + ciphertext)
    key_module = stage / "Stellarry_GNAT" / "_runtime" / "protection_key.py"
    key_module.write_text(
        "from __future__ import annotations\n"
        f"_A={share!r}\n_B={masked!r}\n"
        "def key_material():return bytes(a^b for a,b in zip(_A,_B))\n",
        encoding="utf-8",
    )


def verify_stage(stage: Path) -> None:
    forbidden = [stage / name for name in RESOURCE_DIRS]
    if any(path.exists() for path in forbidden):
        raise RuntimeError("发布暂存区仍含未加密资源目录")
    if not (stage / "protected_payload.bin").is_file():
        raise RuntimeError("加密资源仓未生成")
    for path in stage.rglob("*.py"):
        compile(path.read_text(encoding="utf-8"), str(path), "exec")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("stage", type=Path)
    args = parser.parse_args()
    source = args.source.resolve()
    stage = args.stage.resolve()
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    copy_program(source, stage)
    make_vault(source, stage)
    obfuscate_python(stage)
    verify_stage(stage)
    print(f"Advanced protected stage ready: {stage}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
