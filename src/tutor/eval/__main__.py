"""Report what a course workspace's records say, with no model calls.

    python -m tutor.eval report [FOLDER ...]
    python -m tutor.eval compare BATCH_A BATCH_B

`report`: each workspace (default: the one WORKSPACE_DIR names) gets reports/report.md. See
tutor.eval.report for what it reads and what it leaves out.

`compare`: two batch folders that generated the same items (a regression set, run before
and after a prompt change) are printed side by side, one row per item. See
tutor.eval.regression. Nothing is written.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from tutor.config import Workspace, WorkspaceError, load_env, load_workspace
from tutor.eval.regression import compare, read_run
from tutor.eval.report import write_report


def _workspaces(folders: list[Path]) -> list[Workspace]:
    """The named folders with the checks any workspace gets, or the one in WORKSPACE_DIR."""
    if folders:
        return [load_workspace({"WORKSPACE_DIR": str(folder)}) for folder in folders]
    load_env()  # only when no folder is named: .env is what names the default workspace
    return [load_workspace()]


def main(argv: list[str] | None = None) -> int:
    """Exit code 0: every report written, or the comparison printed; 2: a folder is not a
    course workspace (`report`) or holds no generation record (`compare`)."""
    parser = argparse.ArgumentParser(prog="python -m tutor.eval",
                                     description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    report = sub.add_parser("report", help="write each workspace's reports/report.md")
    report.add_argument("folders", nargs="*", type=Path,
                        help="course workspaces (default: WORKSPACE_DIR)")
    both = sub.add_parser("compare", help="print two runs of the same items side by side")
    both.add_argument("batches", nargs=2, type=Path, metavar="BATCH",
                      help="a batch folder, e.g. <course>/batches/2026-12-06_p3-c-v1")
    args = parser.parse_args(argv)
    if args.command == "compare":
        # A wrong path would otherwise print an empty column that reads as "nothing ran".
        if missing := [b for b in args.batches if not (b / "generation.jsonl").is_file()]:
            print("eval: no generation.jsonl in " + ", ".join(map(str, missing)),
                  file=sys.stderr)
            return 2
        print(compare(*(read_run(batch) for batch in args.batches)), end="")
        return 0
    try:
        workspaces = _workspaces(args.folders)
    except WorkspaceError as e:
        print(f"eval: {e}", file=sys.stderr)
        return 2
    for workspace in workspaces:
        print(write_report(workspace.root, workspace.course))
    return 0


if __name__ == "__main__":
    sys.exit(main())
