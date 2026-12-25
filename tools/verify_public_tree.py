from __future__ import annotations

import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
EXCLUDED = {
    ".git", ".build", ".analysis", "release", "outputs", "research",
    "user_data", "__pycache__", "native_runtime", "target",
}
# Local runtime state and user-imported templates live beside the source tree
# when the app is launched from inside the project. They are never staged by
# either release packager.
GENERATED_RUNTIME_DIRS = (
    Path("framework") / "game_runtime",
    Path("framework") / "imported",
)
# Construct private implementation names without embedding them in the public tree.
DENIED = [bytes(values).decode("ascii").casefold() for values in (
    (99, 117, 100, 97),
    (97, 116, 108, 97, 115, 95, 97, 112, 102),
    (103, 101, 110, 101, 114, 97, 116, 111, 114, 95, 99, 111, 114, 101),
    (111, 102, 102, 108, 105, 110, 101),
    (103, 112, 117),
    (98, 97, 99, 107, 101, 110, 100),
)]
DENIED.extend("".join(map(chr, values)).casefold() for values in (
    (31163, 32447, 29256),
    (31163, 32447, 29983, 25104),
    (29983, 25104, 26680, 24515),
    (26174, 21345, 21152, 36895),
))


def main() -> int:
    failures = []
    required_runtime = {
        "surveyor_runtime.dll", "surveyor_host.exe", "surveyor_occupancy.dll",
    }
    runtime = ROOT / "native_runtime"
    missing = sorted(name for name in required_runtime if not (runtime / name).is_file())
    if missing:
        failures.append("native_runtime: missing required component(s): " + ", ".join(missing))
    for package in (runtime, runtime / "v645", runtime / "v179292",
                    runtime / "adaptive_v7x_36c0"):
        dll = package / "surveyor_runtime.dll"
        if not dll.is_file():
            failures.append(f"{dll.relative_to(ROOT)}: missing runtime bridge")
            continue
        binary = dll.read_bytes()
        if (b"planet positions generator resolved" not in binary or
                b"runtime mutation disabled at compile time" in binary):
            failures.append(f"{dll.relative_to(ROOT)}: game runtime calls disabled")
        if package.name in {"adaptive_v7x_36c0", "v179292"} and (
            b"manual restore UI action resolved" not in binary
            or b"native options manual-restore action submitted" not in binary
        ):
            failures.append(f"{dll.relative_to(ROOT)}: native restore action is missing")
    for path in ROOT.rglob("*"):
        if not path.is_file() or any(part in EXCLUDED for part in path.parts):
            continue
        if any(path.is_relative_to(ROOT / prefix) for prefix in GENERATED_RUNTIME_DIRS):
            continue
        relative = str(path.relative_to(ROOT)).casefold()
        if path.name == "Cargo.lock" or "desktop-licenses" in path.parts:
            # Third-party dependency names and licenses are attribution, not product implementation.
            continue
        for denied in DENIED:
            if denied in relative:
                failures.append(f"{path.relative_to(ROOT)}: restricted path marker")
        if path.suffix.casefold() in {".dll", ".exe", ".ico", ".png", ".db"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore").casefold()
        # Only the System32 driver filename in the capability probe is allowed.
        # All other source, docs, paths and generation markers remain checked.
        if path == Path(__file__).resolve() or path.relative_to(ROOT).as_posix() == "Stellarry_GNAT/integrations/calibration_progress.py":
            text = text.replace('ctypes.windll("nvcuda.dll", winmode=0x800)', "", 1)
        for denied in DENIED:
            if denied in text:
                failures.append(f"{path.relative_to(ROOT)}: restricted implementation marker")
    if failures:
        print("\n".join(failures))
        return 1
    print("公开目录边界检查通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
