from __future__ import annotations

import argparse
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from .core import DEFAULT_MODEL
from .executor import execute_plan, undo_manifest
from .llm import ensure_ollama, ollama_available
from .planner import build_plan, summarize_plan, write_plan
from .scanner import scan_folder


def _print_summary(summary: dict) -> None:
    print("\nPlan summary")
    print("------------")
    for key in ("items", "files", "approved", "needs_review", "duplicates", "manual_review"):
        print(f"{key}: {summary.get(key)}")
    print("categories:")
    for cat, count in summary.get("by_category", {}).items():
        print(f"  {cat}: {count}")


def cmd_scan(args) -> int:
    root = Path(args.folder).expanduser().resolve()
    if args.deep and not args.yes_deep:
        print("Deep mode can expose project internals. Re-run with --yes-deep if intentional.", file=sys.stderr)
        return 2
    use_llm = not args.no_llm
    if use_llm and not ensure_ollama():
        print("Ollama is not reachable; continuing with rule-based classification only.")
        use_llm = False
    records = scan_folder(root, recursive=args.deep)
    print(f"Scanned {len(records)} top-level records" if not args.deep else f"Scanned {len(records)} recursive records")
    rows = build_plan(
        records,
        root=root,
        use_llm=use_llm,
        model=args.model,
        threshold=args.threshold,
        max_llm_files=args.max_llm_files,
        log=print,
    )
    out_json = Path(args.output).with_suffix(".json")
    json_path, csv_path = write_plan(rows, out_json)
    _print_summary(summarize_plan(rows))
    print(f"\nJSON plan: {json_path}")
    print(f"CSV plan:  {csv_path}")
    print("Review the CSV/JSON first. Nothing has been moved.")
    return 0


def cmd_execute(args) -> int:
    if args.mode == "move" and not args.yes:
        print("Refusing to move without --yes. Run scan, review the plan, then confirm explicitly.", file=sys.stderr)
        return 2
    execute_plan(
        args.plan,
        source_root=args.folder,
        output_root=args.output_root,
        mode=args.mode,
        rename=args.rename,
        yes=args.yes,
        log=print,
    )
    return 0


def cmd_undo(args) -> int:
    undo_manifest(args.manifest, log=print)
    return 0


def cmd_gui(args) -> int:
    from .app import main as gui_main
    gui_main()
    return 0


def cmd_web(args) -> int:
    from .web import main as web_main
    return web_main(port=args.port, open_browser=not args.no_browser)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="smart-file-organizer", description="Local-first AI file organizer")
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="scan and create a reviewed organization plan; does not move files")
    scan.add_argument("folder")
    scan.add_argument("--output", default="organize-plan.json", help="output plan path (.json)")
    scan.add_argument("--model", default=DEFAULT_MODEL)
    scan.add_argument("--threshold", type=float, default=0.65)
    scan.add_argument("--max-llm-files", type=int, default=40)
    scan.add_argument("--deep", action="store_true", help="scan recursively instead of safe shallow mode")
    scan.add_argument("--yes-deep", action="store_true", help="confirm recursive scan")
    scan.add_argument("--no-llm", action="store_true", help="disable Ollama and use rules only")
    scan.set_defaults(func=cmd_scan)

    exe = sub.add_parser("execute", help="execute approved rows of a reviewed plan")
    exe.add_argument("plan")
    exe.add_argument("folder")
    exe.add_argument("--output-root", default=None, help="defaults to the source folder itself")
    exe.add_argument("--mode", choices=["move", "copy"], default="move")
    exe.add_argument("--rename", action="store_true", help="use AI suggested filenames; default keeps original names")
    exe.add_argument("--yes", action="store_true", help="explicit confirmation for moving files")
    exe.set_defaults(func=cmd_execute)

    undo = sub.add_parser("undo", help="undo operations from a manifest")
    undo.add_argument("manifest")
    undo.set_defaults(func=cmd_undo)

    gui = sub.add_parser("gui", help="open legacy desktop interface")
    gui.set_defaults(func=cmd_gui)

    web = sub.add_parser("web", help="open the local web interface")
    web.add_argument("--port", type=int, default=0, help="preferred local port; 0 chooses a free port")
    web.add_argument("--no-browser", action="store_true", help="do not open the browser automatically")
    web.set_defaults(func=cmd_web)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
