from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from Stellarry_GNAT.integrations.entry_path_calibration import trace_entry_paths


TRACE_ROOT = PROJECT_ROOT / ".build" / "entry_trace"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Prepare indirect-call trace points from the selected EXE entry path"
    )
    parser.add_argument("executable", type=Path)
    args = parser.parse_args()

    executable = args.executable.resolve()
    report = trace_entry_paths(executable)
    TRACE_ROOT.mkdir(parents=True, exist_ok=True)
    ranges_path = TRACE_ROOT / "entry_reachable_ranges.tsv"
    summary_path = TRACE_ROOT / "entry_path_summary.json"
    ranges_path.write_text(
        "".join(f"{begin:08X}\t{end:08X}\n" for begin, end in report.code_ranges),
        encoding="ascii",
    )
    summary = {
        "executable": str(executable),
        "entry_rva": f"0x{report.entry_rva:X}",
        "effective_entry_rva": f"0x{report.effective_entry_rva:X}",
        "protected": report.protected,
        "reachable_function_count": len(report.reachable_functions),
        "synthetic_function_count": len(report.synthetic_functions),
        "code_range_count": len(report.code_ranges),
        "instruction_count": report.stats["instructions"],
        "code_bytes": report.stats["code_bytes"],
        "data_tables_scanned": report.stats["data_scans"],
        "truncated": report.truncated,
        "elapsed_seconds": round(report.elapsed_seconds, 3),
        "reachable_ranges_file": str(ranges_path),
    }
    summary_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "entry_rva": summary["entry_rva"],
        "effective_entry_rva": summary["effective_entry_rva"],
        "reachable_function_count": summary["reachable_function_count"],
        "code_range_count": summary["code_range_count"],
        "truncated": summary["truncated"],
        "trace_files": [str(ranges_path), str(summary_path)],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
