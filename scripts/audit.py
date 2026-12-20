import argparse
import sys
from pathlib import Path

# The script lives outside the package, so the repo root must be importable first.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ml.data.audit import (  # noqa: E402
    AuditError,
    build_dictionary,
    sheet_names,
    write_dictionary,
)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Profile a workbook into a data dictionary.")
    parser.add_argument("workbook", help="path to the .xlsx file")
    parser.add_argument("--sheet", default="Flat Data", help="sheet to profile")
    parser.add_argument("--out", default="project_docs/data_dictionary.json")
    parser.add_argument("--list-sheets", action="store_true", help="print sheet names and exit")
    args = parser.parse_args(argv)

    if args.list_sheets:
        for name in sheet_names(args.workbook):
            print(name)
        return 0

    try:
        dictionary = build_dictionary(args.workbook, args.sheet)
    except AuditError as exc:
        print(f"audit failed: {exc}", file=sys.stderr)
        return 1

    write_dictionary(dictionary, args.out)
    print(f"{dictionary['rows']:,} rows, {dictionary['column_count']} columns")
    print(f"usable features: {len(dictionary['usable'])}")
    print(f"written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
