from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from .core import sha256_file
from .planner import load_plan

LOG_DIRNAME = "_organizer_logs"


class ExecutionError(RuntimeError):
    pass


def _approved(value) -> bool:
    return value is True or str(value).strip().lower() in {"1", "true", "yes", "y", "بله"}


def _safe_under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except Exception:
        return False


def unique_destination(dest: Path) -> Path:
    if not dest.exists():
        return dest
    stem, suffix = dest.stem, dest.suffix
    for i in range(1, 1000):
        candidate = dest.with_name(f"{stem}__{i:03d}{suffix}")
        if not candidate.exists():
            return candidate
    raise ExecutionError(f"Too many name collisions for {dest}")


def execute_plan(
    plan_path: str | Path,
    source_root: str | Path,
    output_root: str | Path | None = None,
    mode: str = "move",
    rename: bool = False,
    yes: bool = False,
    log=print,
    progress=None,
) -> Path:
    if mode not in {"move", "copy"}:
        raise ValueError("mode must be move or copy")
    source_root = Path(source_root).expanduser().resolve()
    output_root = Path(output_root).expanduser().resolve() if output_root else source_root
    plan_path = Path(plan_path)
    # The CSV is the human review surface. If it exists next to the JSON, execute the CSV
    # so manual corrections made in Excel are honored.
    if plan_path.suffix.lower() == ".json":
        csv_sibling = plan_path.with_suffix(".csv")
        if csv_sibling.exists():
            try:
                if csv_sibling.stat().st_mtime >= plan_path.stat().st_mtime - 1:
                    plan_path = csv_sibling
            except OSError:
                plan_path = csv_sibling
    rows = load_plan(plan_path)
    selected = []
    for row in rows:
        if row.get("kind") not in {"file", "dir"} or row.get("action") != "organize" or not _approved(row.get("approved")):
            continue
        src = (source_root / row["source"]).resolve()
        if not _safe_under(src, source_root):
            log(f"SKIP unsafe source: {row.get('source')}")
            continue
        selected.append((row, src))

    if not selected:
        raise ExecutionError("No approved file rows found in the plan")
    if mode == "move" and not yes:
        raise ExecutionError("Move mode requires explicit confirmation (--yes)")

    output_root.mkdir(parents=True, exist_ok=True)
    log_dir = output_root / LOG_DIRNAME
    log_dir.mkdir(parents=True, exist_ok=True)
    manifest = log_dir / f"organize-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"

    moved = copied = skipped = errors = 0
    total_selected = len(selected)
    done_count = 0
    with open(manifest, "w", encoding="utf-8") as mf:
        for row, src in selected:
            done_count += 1
            if progress:
                progress("move", done_count, total_selected)
            if not src.exists():
                skipped += 1
                log(f"SKIP missing: {row['source']}")
                continue
            target_dir = str(row.get("target_dir") or "99_نامشخص_و_بازبینی").replace("/", "\\")
            filename = row.get("target_name") or row.get("name") or src.name
            if rename and row.get("suggested_stem"):
                filename = str(row["suggested_stem"]).strip() + src.suffix.lower()
            dest = output_root / target_dir / filename
            if not _safe_under(dest, output_root):
                skipped += 1
                log(f"SKIP unsafe target: {dest}")
                continue
            if src.resolve() == dest.resolve():
                skipped += 1
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            final_dest = unique_destination(dest)
            record = {
                "operation": mode,
                "source": str(src),
                "source_rel": row["source"],
                "dest": str(final_dest),
                "size": src.stat().st_size if src.is_file() else 0,
                "kind": row.get("kind", "file"),
                "time": time.time(),
                "sha256": "",
            }
            try:
                # Hash small/medium files for safer undo verification; skip huge installers for speed.
                if src.is_file() and src.stat().st_size <= 250 * 1024 * 1024:
                    record["sha256"] = sha256_file(src)
                if mode == "copy":
                    if src.is_dir():
                        shutil.copytree(src, final_dest)
                    else:
                        shutil.copy2(src, final_dest)
                    copied += 1
                else:
                    shutil.move(str(src), str(final_dest))
                    moved += 1
                mf.write(json.dumps(record, ensure_ascii=False) + "\n")
                mf.flush()
            except Exception as exc:
                errors += 1
                log(f"ERROR {row['source']}: {exc}")

    log(f"Done. moved={moved} copied={copied} skipped={skipped} errors={errors}")
    log(f"Manifest: {manifest}")
    return manifest


def undo_manifest(manifest_path: str | Path, log=print, progress=None) -> None:
    manifest_path = Path(manifest_path)
    lines = manifest_path.read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines if line.strip()]
    restored = deleted_copies = skipped = errors = 0
    conflict_dir = manifest_path.parent / "_undo_conflicts"
    total_records = len(records)
    undo_done = 0
    for rec in reversed(records):
        undo_done += 1
        if progress:
            progress("restore", undo_done, total_records)
        src = Path(rec["source"])
        dest = Path(rec["dest"])
        try:
            if rec.get("operation") == "copy":
                if not dest.exists():
                    skipped += 1
                    continue
                expected_hash = rec.get("sha256")
                if expected_hash and dest.is_file() and dest.stat().st_size <= 250 * 1024 * 1024:
                    if sha256_file(dest) != expected_hash:
                        skipped += 1
                        log(f"SKIP changed copy: {dest}")
                        continue
                if dest.is_dir():
                    shutil.rmtree(dest)
                else:
                    dest.unlink()
                deleted_copies += 1
                continue

            if not dest.exists():
                skipped += 1
                continue
            target = src
            if target.exists():
                conflict_dir.mkdir(parents=True, exist_ok=True)
                target = unique_destination(conflict_dir / src.name)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(dest), str(target))
            restored += 1
        except Exception as exc:
            errors += 1
            log(f"ERROR undo {dest}: {exc}")
    log(f"Undo done. restored={restored} deleted_copies={deleted_copies} skipped={skipped} errors={errors}")
