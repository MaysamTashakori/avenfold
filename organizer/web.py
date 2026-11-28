from __future__ import annotations

import json
import hmac
import os
import threading
import time
import traceback
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .core import DEFAULT_MODEL
from .executor import execute_plan, undo_manifest
from .llm import ensure_ollama, ollama_available
from .planner import (
    ALL_PLAN_CATEGORIES,
    DUPLICATE_CATEGORY,
    _target_rel,
    build_plan,
    load_plan,
    summarize_plan,
    write_plan,
)
from .core import sanitize_component
from .scanner import scan_folder
from .security import LocalSecurity, data_dir

UNKNOWN_CATEGORY = "99_نامشخص_و_بازبینی"
SENSITIVE_CATEGORY = "10_محرمانه_و_کلیدها"
SECURITY = LocalSecurity()


def project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def plans_dir() -> Path:
    if os.environ.get("SMART_ORGANIZER_PLANS"):
        return Path(os.environ["SMART_ORGANIZER_PLANS"]).expanduser().resolve()
    try:
        import sys
        if getattr(sys, "frozen", False):
            # Installed/portable exe: plans are user data, so they belong in the user
            # data directory — never in the install folder (wiped on upgrade) or in
            # whatever working directory a shortcut happens to use.
            return data_dir() / "plans"
    except Exception:
        pass
    return project_root() / "plans"


def now() -> float:
    return time.time()


class JobLog:
    def __init__(self, job: dict):
        self.job = job

    def __call__(self, message):
        text = str(message).strip()
        if not text:
            return
        self.job["log"].append({"time": time.strftime("%H:%M:%S"), "text": text[:1200]})
        if len(self.job["log"]) > 500:
            del self.job["log"][:-500]

    def progress(self, phase: str, current: int, total: int):
        self.job["progress"] = {
            "phase": phase,
            "current": int(current),
            "total": int(total),
            "percent": round(100 * current / total) if total else 0,
        }


class WebState:
    def __init__(self):
        self.lock = threading.RLock()
        self.token = uuid.uuid4().hex
        self.folder = SECURITY.settings.get("folder") or str(Path.home() / "Desktop")
        self.model = SECURITY.settings.get("model") or DEFAULT_MODEL
        self.rows: list[dict] = []
        self.plan_json: Path | None = None
        self.plan_csv: Path | None = None
        self.plan_source: str = ""
        self.jobs: dict[str, dict] = {}
        self.history = self._load_history()
        self.last_ping = now()
        self.shutdown_requested = False
        self.load_latest_plan()

    def load_latest_plan(self):
        try:
            candidates = sorted(plans_dir().glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
            for candidate in candidates:
                if candidate.name.startswith("test-"):
                    continue
                rows = load_plan(candidate)
                if rows:
                    self.rows = rows
                    self.plan_json = candidate
                    self.plan_csv = candidate.with_suffix(".csv")
                    self.plan_source = candidate.name
                    break
        except Exception:
            pass

    def new_job(self, kind: str, title: str) -> dict:
        job = {
            "id": uuid.uuid4().hex[:12],
            "kind": kind,
            "title": title,
            "status": "running",
            "created": now(),
            "finished": None,
            "log": [],
            "progress": {"phase": "start", "current": 0, "total": 0, "percent": 0},
            "result": {},
            "error": "",
        }
        with self.lock:
            self.jobs[job["id"]] = job
        return job

    def finish_job(self, job: dict, error: str = ""):
        job["status"] = "error" if error else "done"
        job["error"] = error
        job["finished"] = now()
        entry = {
            "id": job["id"], "kind": job["kind"], "status": job["status"],
            "created": job["created"], "finished": job["finished"], "events": len(job["log"]),
        }
        try:
            history_file = data_dir() / "activity.jsonl"
            history_file.parent.mkdir(parents=True, exist_ok=True)
            with history_file.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(entry) + "\n")
            self.history.append(entry)
            self.history = self.history[-100:]
        except OSError:
            pass

    @staticmethod
    def _load_history() -> list[dict]:
        try:
            lines = (data_dir() / "activity.jsonl").read_text(encoding="utf-8").splitlines()[-100:]
            return [json.loads(line) for line in lines if line.strip()]
        except (OSError, ValueError):
            return []

    def summary(self) -> dict:
        with self.lock:
            return summarize_plan(self.rows) if self.rows else {
                "items": 0, "files": 0, "approved": 0, "needs_review": 0,
                "duplicates": 0, "manual_review": 0, "by_category": {},
            }


STATE = WebState()


def row_id(row: dict) -> str:
    return str(row.get("id", ""))


def recompute_target(row: dict) -> None:
    row["category"] = str(row.get("category") or UNKNOWN_CATEGORY)
    row["topic"] = sanitize_component(str(row.get("topic") or ""), "", 60)
    target_dir = _target_rel(row)
    if row.get("duplicate_of") and row.get("category") == DUPLICATE_CATEGORY:
        parent = sanitize_component(row.get("parent") or "ریشه", "ریشه", 80)
        target_dir = f"{DUPLICATE_CATEGORY}/{parent}"
    row["target_dir"] = target_dir
    row["target_name"] = row.get("target_name") or row.get("name") or ""
    row["target_rel"] = f"{target_dir}/{row['target_name']}" if row.get("target_name") else target_dir


def save_rows() -> tuple[str, str]:
    with STATE.lock:
        if not STATE.plan_json:
            plans_dir().mkdir(parents=True, exist_ok=True)
            STATE.plan_json = plans_dir() / f"organize-plan-{time.strftime('%Y%m%d-%H%M%S')}.json"
        STATE.plan_json.parent.mkdir(parents=True, exist_ok=True)
        STATE.plan_json, STATE.plan_csv = write_plan(STATE.rows, STATE.plan_json, STATE.plan_json.with_suffix(".csv"))
        return str(STATE.plan_json), str(STATE.plan_csv)


def ensure_no_running_job() -> None:
    with STATE.lock:
        running = next((job for job in STATE.jobs.values() if job.get("status") == "running"), None)
    if running:
        raise ValueError("یک عملیات دیگر در حال اجراست؛ اول تمام شدنش را صبر کن")


def start_scan(payload: dict) -> dict:
    ensure_no_running_job()
    folder = str(payload.get("folder") or STATE.folder).strip()
    root = Path(folder).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("پوشه پیدا نشد")
    deep = bool(payload.get("deep"))
    use_llm = bool(payload.get("use_llm", True))
    provider = SECURITY.settings.get("provider", "ollama")
    base_url = SECURITY.settings.get("base_url", "")
    model = str(payload.get("model") or SECURITY.settings.get("model") or DEFAULT_MODEL).strip() or DEFAULT_MODEL
    if provider != "ollama" and use_llm and not payload.get("cloud_consent"):
        raise ValueError("Explicit consent required before sending filenames to a cloud model")
    try:
        threshold = float(payload.get("threshold") or 0.65)
    except Exception:
        threshold = 0.65
    cloud = provider != "ollama"
    default_max = 500 if cloud else 40
    cap = 1000 if cloud else 120
    try:
        max_llm_files = max(0, min(cap, int(payload.get("max_llm_files") or default_max)))
    except Exception:
        max_llm_files = default_max

    job = STATE.new_job("scan", "اسکن و ساخت نقشه")

    def worker():
        log = JobLog(job)
        try:
            log("شروع اسکن؛ هیچ فایلی جابه‌جا نمی‌شود")
            records = scan_folder(root, recursive=deep)
            log(f"{len(records):,} مورد پیدا شد".replace(",", "٬"))
            llm_active = False
            if use_llm and provider == "ollama":
                llm_active = ensure_ollama()
                log("مدل محلی آماده است" if llm_active else "Ollama در دسترس نیست؛ فقط قواعد قطعی استفاده می‌شود")
            elif use_llm:
                llm_active = True
                log("Cloud model enabled: filenames and extensions only; no content excerpts")
            rows = build_plan(
                records,
                root=root,
                use_llm=llm_active,
                model=model,
                threshold=threshold,
                max_llm_files=max_llm_files,
                log=log,
                provider=provider,
                base_url=base_url,
                api_key=SECURITY.api_key,
                progress=log.progress,
            )
            plans_dir().mkdir(parents=True, exist_ok=True)
            out = plans_dir() / f"organize-plan-{time.strftime('%Y%m%d-%H%M%S')}.json"
            json_path, csv_path = write_plan(rows, out)
            with STATE.lock:
                STATE.folder = str(root)
                STATE.model = model
                STATE.rows = rows
                STATE.plan_json = json_path
                STATE.plan_csv = csv_path
                STATE.plan_source = json_path.name
            SECURITY.settings["folder"] = str(root)
            SECURITY._save()
            summary = summarize_plan(rows)
            job["result"] = {"summary": summary, "plan_json": str(json_path), "plan_csv": str(csv_path)}
            log("نقشه ساخته شد؛ هنوز هیچ فایلی جابه‌جا نشده است")
            STATE.finish_job(job)
        except Exception as exc:
            log(f"خطا: {exc}")
            job["result"] = {"traceback": traceback.format_exc()[-2000:]}
            STATE.finish_job(job, str(exc))

    threading.Thread(target=worker, daemon=True).start()
    return job


def start_execute(payload: dict) -> dict:
    ensure_no_running_job()
    if not payload.get("confirm"):
        raise ValueError("تأیید صریح لازم است")
    with STATE.lock:
        if not STATE.plan_json or not STATE.rows:
            raise ValueError("اول نقشه بساز یا باز کن")
        approved = sum(1 for row in STATE.rows if row.get("approved") is True and row.get("action") == "organize")
        if not approved:
            raise ValueError("هیچ ردیف تأییدشده‌ای وجود ندارد")
        folder = STATE.folder
        plan_path = STATE.plan_json
    save_rows()
    job = STATE.new_job("execute", "انتقال فایلهای تأییدشده")

    def worker():
        log = JobLog(job)
        try:
            log("شروع انتقال؛ حالت MOVE است نه COPY")
            manifest = execute_plan(
                plan_path,
                source_root=folder,
                output_root=folder,
                mode="move",
                rename=False,
                yes=True,
                log=log,
                progress=log.progress,
            )
            job["result"] = {"manifest": str(manifest)}
            log("انتقال تمام شد")
            STATE.finish_job(job)
        except Exception as exc:
            log(f"خطا: {exc}")
            job["result"] = {"traceback": traceback.format_exc()[-2000:]}
            STATE.finish_job(job, str(exc))

    threading.Thread(target=worker, daemon=True).start()
    return job


def start_undo(payload: dict) -> dict:
    ensure_no_running_job()
    if not payload.get("confirm"):
        raise ValueError("تأیید صریح لازم است")
    name = str(payload.get("manifest") or "")
    if not name or Path(name).name != name:
        raise ValueError("manifest معتبر نیست")
    manifest = (Path(STATE.folder) / "_organizer_logs" / name).resolve()
    root = (Path(STATE.folder) / "_organizer_logs").resolve()
    try:
        manifest.relative_to(root)
    except Exception:
        raise ValueError("manifest خارج از مسیر مجاز است")
    if not manifest.is_file():
        raise ValueError("manifest پیدا نشد")
    job = STATE.new_job("undo", "بازگرداندن انتقال")

    def worker():
        log = JobLog(job)
        try:
            log("شروع undo")
            undo_manifest(manifest, log=log, progress=log.progress)
            job["result"] = {"manifest": str(manifest)}
            log("undo تمام شد")
            STATE.finish_job(job)
        except Exception as exc:
            log(f"خطا: {exc}")
            job["result"] = {"traceback": traceback.format_exc()[-2000:]}
            STATE.finish_job(job, str(exc))

    threading.Thread(target=worker, daemon=True).start()
    return job


def open_plan(payload: dict) -> dict:
    filename = str(payload.get("plan") or "")
    if not filename or Path(filename).name != filename:
        raise ValueError("نام نقشه معتبر نیست")
    path = (plans_dir() / filename).resolve()
    try:
        path.relative_to(plans_dir().resolve())
    except Exception:
        raise ValueError("مسیر نقشه مجاز نیست")
    if not path.is_file():
        raise ValueError("نقشه پیدا نشد")
    rows = load_plan(path)
    for row in rows:
        recompute_target(row)
    with STATE.lock:
        STATE.rows = rows
        STATE.plan_json = path
        STATE.plan_csv = path.with_suffix(".csv")
        STATE.plan_source = path.name
    return {"summary": STATE.summary(), "plan_json": str(path), "plan_csv": str(path.with_suffix(".csv"))}


def update_rows(payload: dict) -> dict:
    updates = payload.get("rows")
    if not isinstance(updates, list):
        raise ValueError("rows لازم است")
    force = bool(payload.get("force"))
    by_id = {row_id(row): row for row in STATE.rows}
    changed = 0
    rejected = []
    categories = set(ALL_PLAN_CATEGORIES)
    for update in updates[:500]:
        if not isinstance(update, dict):
            continue
        row = by_id.get(str(update.get("id", "")))
        if not row:
            continue
        requested_approved = update.get("approved", row.get("approved"))
        approved = requested_approved is True or str(requested_approved).lower() in {"1", "true", "yes", "بله"}
        category = str(update.get("category", row.get("category", UNKNOWN_CATEGORY)))
        if category not in categories:
            category = UNKNOWN_CATEGORY
        topic = str(update.get("topic", row.get("topic", "")))[:120]
        dangerous = category in {UNKNOWN_CATEGORY, SENSITIVE_CATEGORY} or row.get("rule_category") == SENSITIVE_CATEGORY or row.get("kind") == "dir"
        auto_unapproved = False
        if approved and dangerous and not force:
            # Editing a row into a risky category must never silently keep it executable.
            approved = False
            auto_unapproved = True
        row["category"] = category
        row["topic"] = topic
        row["approved"] = approved
        row["action"] = "organize" if approved else "manual_review"
        recompute_target(row)
        if auto_unapproved:
            rejected.append({"id": row.get("id"), "name": row.get("name"), "reason": "auto_unapproved_sensitive_or_unknown"})
        changed += 1
    json_path, csv_path = save_rows()
    return {"changed": changed, "rejected": rejected, "summary": STATE.summary(), "plan_json": json_path, "plan_csv": csv_path}


def list_plans() -> list[dict]:
    result = []
    try:
        for path in sorted(plans_dir().glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:40]:
            try:
                rows = load_plan(path)
                summary = summarize_plan(rows)
            except Exception:
                summary = {}
            result.append({
                "name": path.name,
                "mtime": path.stat().st_mtime,
                "size": path.stat().st_size,
                "items": summary.get("items", 0),
                "approved": summary.get("approved", 0),
            })
    except Exception:
        pass
    return result


def list_manifests() -> list[dict]:
    log_dir = Path(STATE.folder) / "_organizer_logs"
    result = []
    try:
        for path in sorted(log_dir.glob("organize-*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True):
            result.append({"name": path.name, "mtime": path.stat().st_mtime, "size": path.stat().st_size})
    except Exception:
        pass
    return result


def report_data() -> dict:
    from collections import Counter
    with STATE.lock:
        rows = list(STATE.rows)
        jobs = list(STATE.jobs.values())
        history = list(STATE.history)
    categories = Counter(row.get("category", UNKNOWN_CATEGORY) for row in rows)
    return {
        "summary": summarize_plan(rows),
        "categories": categories,
        "pending_files": sum(row.get("kind") == "file" and not row.get("approved") for row in rows),
        "pending_directories": sum(row.get("kind") == "dir" and not row.get("approved") for row in rows),
        "similar_names": sum(bool(row.get("similar_to")) for row in rows),
        "low_confidence": sum(float(row.get("confidence") or 0) < .7 for row in rows),
        "approved_bytes": sum(int(row.get("size") or 0) for row in rows if row.get("approved")),
        "jobs": history[-20:] + [
            {"id": j["id"], "kind": j["kind"], "status": j["status"],
             "created": j["created"], "finished": j["finished"],
             "events": len(j["log"])}
            for j in jobs[-20:] if j["status"] == "running"
        ],
        "agents": [
            {"id": "scanner", "task": "Inventory filenames and metadata", "status": "ready"},
            {"id": "extractor", "task": "Extract safe evidence", "status": "ready"},
            {"id": "dedupe", "task": "Verify exact duplicates with SHA-256", "status": "ready"},
            {"id": "classifier", "task": "Suggest categories with rules and optional model", "status": "ready"},
            {"id": "reviewer", "task": "Hold sensitive and ambiguous items for human review", "status": "ready"},
            {"id": "executor", "task": "Move approved items and record undo manifest", "status": "ready"},
        ],
    }


INDEX_HTML = r'''<!doctype html>
<html lang="fa" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>مرتب‌ساز هوشمند</title>
<style>
:root{
  --bg:#f4f8f5;--card:#ffffff;--muted:#e7efe9;--ink:#102119;--sub:#617267;--line:#d8e5dc;
  --live:#18c878;--live2:#37ee94;--onlive:#062015;--danger:#d54848;--amber:#c98a16;
  --shadow:0 12px 40px rgba(14,64,39,.08);--ease:cubic-bezier(.23,1,.32,1)
}
*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;background:radial-gradient(circle at 12% 0%,rgba(55,238,148,.14),transparent 32rem),var(--bg);color:var(--ink);font-family:Vazirmatn,IRANSans,"Segoe UI",Tahoma,Arial,sans-serif;overflow-x:hidden}button,input,select{font:inherit}button{cursor:pointer}.shell{width:min(1480px,100%);margin:auto;padding:18px}
.header{display:flex;align-items:center;gap:14px;margin-bottom:18px}.brand{width:56px;height:56px;border-radius:1rem;background:linear-gradient(135deg,var(--live),var(--live2));display:grid;place-items:center;color:var(--onlive);box-shadow:0 10px 30px rgba(24,200,120,.26)}.brand svg{width:31px;height:31px}.title{margin:0;font-size:clamp(25px,4vw,42px);letter-spacing:-.04em;font-weight:950}.title span{color:var(--live)}.local-chip{margin-inline-start:auto;display:flex;align-items:center;gap:8px;border:1px solid var(--line);background:rgba(255,255,255,.72);backdrop-filter:blur(10px);padding:8px 12px;border-radius:999px;color:var(--sub);font-size:13px}.pulse{width:8px;height:8px;border-radius:50%;background:var(--live);box-shadow:0 0 0 0 rgba(24,200,120,.6);animation:pulse 1.8s infinite}@keyframes pulse{70%{box-shadow:0 0 0 9px rgba(24,200,120,0)}100%{box-shadow:0 0 0 0 rgba(24,200,120,0)}}
.hero{display:grid;grid-template-columns:1.45fr .85fr;gap:16px;margin-bottom:16px}.card{background:rgba(255,255,255,.83);border:1px solid var(--line);border-radius:1rem;box-shadow:var(--shadow);backdrop-filter:blur(14px)}.control-card{padding:16px}.section-title{display:flex;align-items:center;gap:9px;font-weight:900;font-size:17px;margin:0 0 14px}.section-title svg{width:21px;height:21px;color:var(--live)}.field{display:flex;align-items:center;gap:10px;border:1px solid var(--line);border-radius:.75rem;background:#fbfdfc;padding:8px 10px;min-width:0;transition:.22s var(--ease)}.field:focus-within{border-color:var(--live);box-shadow:0 0 0 4px rgba(24,200,120,.12)}.iconbox{width:39px;height:39px;border-radius:.75rem;background:var(--muted);color:var(--live);display:grid;place-items:center;flex:0 0 auto}.iconbox svg{width:20px;height:20px}.field-inner{flex:1;min-width:0}.field-label{display:block;font-size:11px;color:var(--sub);margin-bottom:1px}.field input,.field select{width:100%;min-width:0;border:0;outline:0;background:transparent;font-weight:850;color:var(--ink);height:30px}.form-grid{display:grid;grid-template-columns:2fr 1fr 100px;gap:10px}.switch-row{display:flex;align-items:center;gap:10px;border:1px solid var(--line);border-radius:.75rem;padding:9px 10px;background:#fbfdfc;min-width:0}.switch-row span{white-space:nowrap;font-size:13px;font-weight:750}.switch{position:relative;width:46px;height:26px;flex:0 0 auto}.switch input{position:absolute;opacity:0;inset:0}.switch i{position:absolute;inset:0;border-radius:999px;background:#b9c8be;transition:.22s var(--ease)}.switch i:after{content:"";position:absolute;top:3px;right:3px;width:20px;height:20px;border-radius:50%;background:white;box-shadow:0 2px 8px rgba(0,0,0,.22);transition:.22s var(--ease)}.switch input:checked+i{background:var(--live)}.switch input:checked+i:after{transform:translateX(-20px)}.actions-line{display:flex;flex-wrap:wrap;gap:9px;margin-top:12px}.btn{border:0;border-radius:.75rem;padding:11px 15px;font-weight:900;display:inline-flex;align-items:center;justify-content:center;gap:8px;transition:.22s var(--ease);min-height:43px}.btn:active{transform:scale(.97)}.btn svg{width:18px;height:18px}.btn-primary{background:linear-gradient(135deg,var(--live),var(--live2));color:var(--onlive);box-shadow:0 8px 22px rgba(24,200,120,.22)}.btn-soft{background:var(--muted);color:var(--ink)}.btn-ghost{background:transparent;border:1px solid var(--line);color:var(--sub)}.btn-danger{background:#fff0f0;color:var(--danger);border:1px solid #f1c9c9}.btn[disabled]{opacity:.45;cursor:not-allowed;transform:none}.btn-big{width:100%;height:52px;font-size:17px}.tiny-note{font-size:12px;color:var(--sub);margin-top:9px;line-height:1.7}.stats{display:grid;grid-template-columns:repeat(2,1fr);gap:10px;padding:12px}.stat{border-radius:.875rem;border:1px solid var(--line);background:#fbfdfc;padding:13px;min-width:0}.stat .num{font-size:clamp(28px,4vw,42px);font-weight:950;letter-spacing:-.04em;line-height:1;font-variant-numeric:tabular-nums}.stat .word{font-size:12px;color:var(--sub);margin-top:6px}.stat.live{background:linear-gradient(135deg,var(--live),var(--live2));border:0;color:var(--onlive)}.stat.live .word{color:rgba(6,32,21,.68)}.stat.warn .num{color:var(--amber)}.stat.danger .num{color:var(--danger)}
.workspace{display:grid;grid-template-columns:minmax(0,1fr) minmax(280px,340px);gap:16px;align-items:start}.workspace>*,.hero>*,.form-grid>*,.stats{min-width:0}.review-card{padding:14px;min-width:0}.toolbar{display:flex;flex-wrap:wrap;align-items:center;gap:9px;margin-bottom:12px}.search{flex:1 1 230px}.chips{display:flex;flex-wrap:wrap;gap:7px}.chip{border:1px solid var(--line);background:#fff;border-radius:999px;padding:8px 11px;font-weight:800;color:var(--sub);transition:.2s var(--ease)}.chip.active{background:var(--ink);color:#fff;border-color:var(--ink)}.rows{display:grid;gap:9px}.file-row{display:grid;grid-template-columns:52px minmax(220px,1.3fr) 190px 150px 76px;gap:10px;align-items:center;padding:10px;border:1px solid var(--line);border-radius:.875rem;background:#fff;transition:.22s var(--ease)}.file-row:hover{border-color:rgba(24,200,120,.5);transform:translateY(-1px)}.file-row.approved{background:linear-gradient(90deg,rgba(55,238,148,.12),#fff 42%)}.file-row.review{background:#fffdf6}.file-row.sensitive{background:#fff8f8}.approve-wrap{display:grid;place-items:center}.file-main{min-width:0}.file-name{font-weight:900;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;direction:auto;text-align:right}.path-line{font-size:11px;color:var(--sub);margin-top:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;direction:ltr;text-align:right}.evidence{font-size:11px;color:#718176;margin-top:5px;line-height:1.5;max-height:34px;overflow:hidden}.cat-select,.topic-input{width:100%;border:1px solid var(--line);border-radius:.7rem;background:#fbfdfc;padding:9px;outline:0;font-size:12px;font-weight:800;min-width:0}.cat-select:focus,.topic-input:focus{border-color:var(--live);box-shadow:0 0 0 3px rgba(24,200,120,.1)}.conf{justify-self:center;border-radius:999px;padding:6px 8px;background:var(--muted);font-size:12px;font-weight:900;font-variant-numeric:tabular-nums}.kind-badge{display:inline-grid;place-items:center;border-radius:999px;background:var(--muted);color:var(--sub);font-size:10px;font-weight:900;padding:3px 7px;margin-inline-start:6px;vertical-align:middle}.kind-badge.dir{background:#e8f0ff;color:#285ca8}.kind-badge.dup{background:#ffe7e7;color:#a53333}.conf.low{background:#fff2d8;color:#9a6500}.conf.high{background:#dbf9e9;color:#087643}.pager{display:flex;align-items:center;justify-content:center;gap:8px;margin:13px 0 2px}.pager button{border:1px solid var(--line);border-radius:.7rem;background:white;padding:7px 10px;font-weight:850}.pager button.active{background:var(--ink);color:white}.side{position:sticky;top:14px;display:grid;gap:13px}.ticket{background:linear-gradient(145deg,#10bd71,#37ee94);color:var(--onlive);border-radius:1rem;padding:16px;box-shadow:0 18px 45px rgba(24,200,120,.25);position:relative;overflow:hidden}.ticket:after{content:"";position:absolute;width:180px;height:180px;border:1px solid rgba(255,255,255,.18);border-radius:50%;left:-70px;top:-70px}.ticket-label{font-size:12px;opacity:.7}.ticket-num{font-size:58px;font-weight:950;line-height:1;letter-spacing:-.05em;font-variant-numeric:tabular-nums;margin:7px 0 4px}.ticket-path{font-size:11px;word-break:break-all;background:rgba(255,255,255,.16);padding:8px;border-radius:.7rem;margin:10px 0 12px}.ticket .btn-primary{background:#062015;color:#7dffbe;box-shadow:none}.panel{padding:14px}.logbox{height:190px;overflow:auto;background:#0b1712;color:#baf8d6;border-radius:.8rem;padding:10px;font-size:11px;line-height:1.7;direction:ltr;text-align:left}.logbox div{direction:rtl;text-align:right}.status-line{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--sub);margin-bottom:8px}.spinner{width:16px;height:16px;border:2px solid var(--line);border-top-color:var(--live);border-radius:50%;animation:spin .8s linear infinite}@keyframes spin{to{transform:rotate(360deg)}}.manifest-list{display:grid;gap:7px;max-height:120px;overflow:auto}.manifest-item{display:flex;align-items:center;justify-content:space-between;gap:8px;border:1px solid var(--line);border-radius:.7rem;padding:8px;font-size:12px}.empty{border:1px dashed var(--line);border-radius:1rem;padding:35px;text-align:center;color:var(--sub);background:#fbfdfc}.modal-back{position:fixed;inset:0;background:rgba(5,19,13,.48);backdrop-filter:blur(6px);display:none;place-items:center;z-index:20;padding:18px}.modal-back.open{display:grid}.modal{width:min(480px,100%);background:white;border-radius:1rem;padding:18px;box-shadow:0 24px 80px rgba(0,0,0,.22)}.modal h3{margin:0 0 8px;font-size:22px}.modal p{color:var(--sub);line-height:1.8;margin:0 0 14px}.modal-actions{display:flex;gap:8px;justify-content:flex-end}.flow{display:grid;grid-template-columns:repeat(3,1fr);gap:7px;margin-top:13px}.flow-step{border:1px solid var(--line);border-radius:.75rem;background:#fbfdfc;padding:9px;text-align:center;font-size:12px;font-weight:850;color:var(--sub);position:relative}.flow-step.active{background:rgba(55,238,148,.18);border-color:rgba(24,200,120,.45);color:var(--onlive)}.flow-num{display:block;font-size:20px;font-weight:950;color:var(--live);line-height:1}.small-select{width:100%;border:1px solid var(--line);border-radius:.7rem;background:#fff;padding:9px;font-size:12px}.hidden{display:none!important}
@media(max-width:1100px){.hero,.workspace{grid-template-columns:1fr}.side{position:static}.file-row{grid-template-columns:46px minmax(180px,1fr) 150px;grid-template-areas:"approve main cat" "approve topic conf"}.approve-wrap{grid-area:approve}.file-main{grid-area:main}.catbox{grid-area:cat}.topicbox{grid-area:topic}.conf{grid-area:conf}}
@media(max-width:680px){.shell{padding:10px}.header{align-items:flex-start}.brand{width:45px;height:45px}.local-chip{display:none}.form-grid{grid-template-columns:1fr}.stats{grid-template-columns:repeat(2,1fr)}.file-row{grid-template-columns:48px minmax(0,1fr);grid-template-areas:"approve main" "approve cat" "approve topic" "approve conf";gap:8px}.file-row{padding:9px}.cat-select,.topic-input{font-size:11px}.ticket-num{font-size:48px}.flow{grid-template-columns:1fr}}
@media(prefers-reduced-motion:reduce){*,*:before,*:after{animation:none!important;transition:none!important}}
</style>
</head>
<body>
<div class="shell">
  <header class="header">
    <div class="brand" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M8 13h8M8 17h5"/></svg></div>
    <h1 class="title">مرتب‌ساز <span>هوشمند</span></h1>
    <div class="local-chip"><i class="pulse"></i> محلی و خصوصی</div>
  </header>

  <section class="hero">
    <div class="card control-card">
      <h2 class="section-title"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 21l-4.3-4.3"/><circle cx="11" cy="11" r="7"/></svg> اسکن</h2>
      <div class="form-grid">
        <label class="field"><span class="iconbox"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg></span><span class="field-inner"><span class="field-label">پوشه</span><input id="folderInput" spellcheck="false"></span></label>
        <label class="field"><span class="iconbox"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2v4M12 18v4M4.9 4.9l2.8 2.8M16.3 16.3l2.8 2.8M2 12h4M18 12h4M4.9 19.1l2.8-2.8M16.3 7.7l2.8-2.8"/></svg></span><span class="field-inner"><span class="field-label">مدل</span><input id="modelInput" spellcheck="false"></span></label>
        <label class="field"><span class="iconbox"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 3l9 5-9 5-9-5z"/><path d="M3 13l9 5 9-5"/></svg></span><span class="field-inner"><span class="field-label">اطمینان</span><input id="thresholdInput" value="0.65" inputmode="decimal"></span></label>
      </div>
      <div class="actions-line">
        <label class="switch-row"><span>هوش محلی</span><span class="switch"><input id="llmInput" type="checkbox" checked><i></i></span></label>
        <label class="switch-row"><span>عمیق</span><span class="switch"><input id="deepInput" type="checkbox"><i></i></span></label>
        <button class="btn btn-primary" id="scanBtn"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M5 12h14M13 6l6 6-6 6"/></svg> اسکن</button>
        <button class="btn btn-soft" id="reloadBtn"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12a9 9 0 1 1-2.6-6.4"/><path d="M21 3v6h-6"/></svg> تازه‌سازی</button>
      </div>
      <div class="flow" id="flow">
        <div class="flow-step" data-step="scan"><span class="flow-num">۱</span> اسکن</div>
        <div class="flow-step" data-step="review"><span class="flow-num">۲</span> بازبینی</div>
        <div class="flow-step" data-step="move"><span class="flow-num">۳</span> انتقال</div>
      </div>
    </div>
    <div class="card stats" id="stats"></div>
  </section>

  <main class="workspace">
    <section class="card review-card">
      <h2 class="section-title"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 6h16M7 12h10M10 18h4"/></svg> بازبینی</h2>
      <div class="toolbar">
        <label class="field search"><span class="iconbox"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/></svg></span><span class="field-inner"><input id="searchInput" placeholder="جست‌وجو"></span></label>
        <div class="chips" id="filterChips"></div>
        <button class="btn btn-soft" id="approveSafeBtn">تأیید امن</button>
        <button class="btn btn-ghost" id="unapproveBtn">رد</button>
      </div>
      <div class="toolbar" style="margin-top:-4px">
        <select class="small-select" id="planSelect" style="flex:1"></select>
        <button class="btn btn-ghost" id="openPlanBtn">باز کردن</button>
      </div>
      <div id="rowsBox" class="rows"></div>
      <div class="pager" id="pager"></div>
    </section>

    <aside class="side">
      <div class="ticket">
        <div class="ticket-label">آمادهٔ انتقال</div>
        <div class="ticket-num" id="ticketApproved">۰</div>
        <div class="ticket-label">فایل، حالت MOVE</div>
        <div class="ticket-path" id="ticketPath"></div>
        <button class="btn btn-primary btn-big" id="executeBtn"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M5 12h14M13 6l6 6-6 6"/><path d="M5 5v14"/></svg> انتقال</button>
      </div>

      <div class="card panel">
        <h2 class="section-title"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v5h5"/></svg> undo</h2>
        <div class="manifest-list" id="manifestList"></div>
        <div class="actions-line"><button class="btn btn-danger" id="undoBtn" disabled>بازگرداندن</button></div>
      </div>

      <div class="card panel">
        <div class="status-line" id="jobStatus"><span class="spinner hidden" id="spin"></span><span id="jobText">آماده</span></div>
        <div class="logbox" id="logBox"></div>
      </div>

      <div class="card panel">
        <button class="btn btn-ghost" id="csvBtn" style="width:100%">دانلود CSV</button>
        <button class="btn btn-ghost" id="shutdownBtn" style="width:100%;margin-top:8px">خاموش کردن</button>
      </div>
    </aside>
  </main>
</div>

<div class="modal-back" id="confirmModal">
  <div class="modal">
    <h3 id="modalTitle">انتقال</h3>
    <p id="modalText"></p>
    <div class="modal-actions">
      <button class="btn btn-ghost" id="modalCancel">انصراف</button>
      <button class="btn btn-primary" id="modalOk">تأیید</button>
    </div>
  </div>
</div>

<script>
const TOKEN = "__TOKEN__";
const CATEGORIES = __CATEGORIES__;
const UNKNOWN = "99_نامشخص_و_بازبینی";
const SENSITIVE = "10_محرمانه_و_کلیدها";
const DUP = "00_تکراری‌ها";
let rows=[], summary={}, plans=[], manifests=[], filter='all', query='', page=1, pageSize=50, selectedManifest='', activeJob=null, modalAction=null;
const $=id=>document.getElementById(id);
const fa=n=>Number(n||0).toLocaleString('fa-IR');
const pct=n=>Math.round(Number(n||0)*100).toLocaleString('fa-IR')+'٪';
function escapeHtml(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
async function api(path,opts={}){
  opts.headers=Object.assign({'X-Organizer-Token':TOKEN},opts.headers||{});
  if(opts.body && !opts.headers['Content-Type']) opts.headers['Content-Type']='application/json';
  const res=await fetch(path,opts);
  const text=await res.text();
  let data={}; try{data=text?JSON.parse(text):{}}catch{data={error:text}}
  if(!res.ok) throw new Error(data.error||res.statusText);
  return data;
}
function toastLog(msg){const box=$('logBox');const d=document.createElement('div');d.textContent=msg;box.prepend(d)}
function setJobStatus(text,running=false){$('jobText').textContent=text;$('spin').classList.toggle('hidden',!running)}
function statCard(label,value,cls=''){return `<div class="stat ${cls}"><div class="num">${fa(value)}</div><div class="word">${label}</div></div>`}
function renderStats(){
  $('stats').innerHTML=statCard('کل',summary.items)+statCard('آماده',summary.approved,'live')+statCard('بازبینی',summary.needs_review,'warn')+statCard('تکراری',summary.duplicates,'danger');
  $('ticketApproved').textContent=fa(summary.approved||0);
  $('executeBtn').disabled=!summary.approved || !!activeJob;
  $('scanBtn').disabled=!!activeJob;
  if(activeJob) $('undoBtn').disabled=true;
  updateFlow();
}
function updateFlow(){
  const has=summary.items>0, approved=summary.approved>0;
  document.querySelectorAll('.flow-step').forEach(el=>{
    const s=el.dataset.step;
    el.classList.toggle('active',(s==='scan'&&has)||(s==='review'&&has)||(s==='move'&&approved));
  });
}
function rowDangerous(r){return r.category===UNKNOWN||r.category===SENSITIVE||r.rule_category===SENSITIVE||r.kind==='dir'}
function matches(r){
  const q=query.trim().toLowerCase();
  if(q && !(String(r.name).toLowerCase().includes(q)||String(r.source).toLowerCase().includes(q)||String(r.category).toLowerCase().includes(q)||String(r.topic).toLowerCase().includes(q))) return false;
  if(filter==='approved')return !!r.approved;
  if(filter==='review')return !r.approved;
  if(filter==='dup')return !!r.duplicate_of;
  if(filter==='sensitive')return r.category===SENSITIVE||r.rule_category===SENSITIVE;
  if(filter==='dir')return r.kind==='dir';
  if(filter==='low')return Number(r.confidence||0)<0.7;
  return true;
}
function filteredRows(){return rows.filter(matches)}
function renderFilters(){
  const defs=[['all','همه'],['approved','آماده'],['review','بازبینی'],['dup','تکراری'],['sensitive','حساس'],['dir','پوشه'],['low','کم‌اطمینان']];
  $('filterChips').innerHTML=defs.map(([k,w])=>`<button class="chip ${filter===k?'active':''}" data-filter="${k}">${w}</button>`).join('');
  document.querySelectorAll('[data-filter]').forEach(b=>b.onclick=()=>{filter=b.dataset.filter;page=1;renderAll()});
}
function categoryOptions(selected){return CATEGORIES.map(c=>`<option value="${escapeHtml(c)}" ${c===selected?'selected':''}>${escapeHtml(c.replace(/^\d+_/,''))}</option>`).join('')}
function renderRows(){
  const items=filteredRows();
  if(!items.length){$('rowsBox').innerHTML='<div class="empty">موردی نیست</div>';$('pager').innerHTML='';return}
  const pages=Math.max(1,Math.ceil(items.length/pageSize));
  page=Math.min(page,pages);
  const slice=items.slice((page-1)*pageSize,page*pageSize);
  $('rowsBox').innerHTML=slice.map(r=>{
    const cls=r.approved?'approved':(r.category===SENSITIVE||r.rule_category===SENSITIVE?'sensitive':'review');
    const conf=Number(r.confidence||0);
    return `<article class="file-row ${cls}" data-id="${escapeHtml(r.id)}">
      <div class="approve-wrap"><span class="switch"><input class="approve-check" type="checkbox" ${r.approved?'checked':''}><i></i></span></div>
      <div class="file-main">
        <div class="file-name" title="${escapeHtml(r.source)}">${escapeHtml(r.name)}<span class="kind-badge ${r.kind==='dir'?'dir':(r.duplicate_of?'dup':'')}">${r.kind==='dir'?'پوشه':(r.duplicate_of?'تکراری':'فایل')}</span></div>
        <div class="path-line" title="${escapeHtml(r.target_rel)}">مقصد: ${escapeHtml(r.target_rel)}</div>
        ${r.similar_to?`<div class="evidence">نام مشابه: ${escapeHtml(r.similar_to)}</div>`:''}
        <details><summary class="evidence">${escapeHtml(r.reason||'')}</summary><div class="evidence">${escapeHtml(r.evidence||'')}</div></details>
      </div>
      <div class="catbox"><select class="cat-select">${categoryOptions(r.category)}</select></div>
      <div class="topicbox"><input class="topic-input" value="${escapeHtml(r.topic||'')}" placeholder="موضوع"></div>
      <div class="conf ${conf<.7?'low':'high'}">${pct(conf)}</div>
    </article>`
  }).join('');
  document.querySelectorAll('.file-row').forEach(el=>{
    const id=el.dataset.id;
    el.querySelector('.approve-check').addEventListener('change',ev=>toggleRows([id],ev.target.checked));
    el.querySelector('.cat-select').addEventListener('change',ev=>updateRow(id,{category:ev.target.value}));
    el.querySelector('.topic-input').addEventListener('change',ev=>updateRow(id,{topic:ev.target.value}));
  });
  renderPager(pages);
}
function renderPager(pages){
  if(pages<=1){$('pager').innerHTML='';return}
  const nums=[];
  const start=Math.max(1,page-2), end=Math.min(pages,page+2);
  for(let i=start;i<=end;i++)nums.push(i);
  $('pager').innerHTML=`<button ${page===1?'disabled':''} data-p="${page-1}">قبلی</button>`+nums.map(i=>`<button class="${i===page?'active':''}" data-p="${i}">${fa(i)}</button>`).join('')+`<button ${page===pages?'disabled':''} data-p="${page+1}">بعدی</button>`;
  document.querySelectorAll('.pager button').forEach(b=>b.onclick=()=>{page=Number(b.dataset.p);renderRows()});
}
function renderPlans(){
  $('planSelect').innerHTML=plans.map(p=>`<option value="${escapeHtml(p.name)}">${escapeHtml(p.name)} · ${fa(p.items)}</option>`).join('');
}
function renderManifests(){
  if(!manifests.length){$('manifestList').innerHTML='<div class="empty" style="padding:16px">manifest نیست</div>';return}
  $('manifestList').innerHTML=manifests.map(m=>`<label class="manifest-item"><span>${escapeHtml(m.name)}</span><input type="radio" name="manifest" value="${escapeHtml(m.name)}"></label>`).join('');
  document.querySelectorAll('input[name=manifest]').forEach(x=>x.onchange=()=>{selectedManifest=x.value;$('undoBtn').disabled=!!activeJob});
}
function renderAll(){renderStats();renderFilters();renderRows();renderPlans();renderManifests()}
async function refresh(){
  const state=await api('/api/state');
  $('folderInput').value=state.folder;$('modelInput').value=state.model;
  $('ticketPath').textContent=state.plan_csv||'نقشه‌ای باز نشده';
  const plan=await api('/api/plan');
  rows=plan.rows||[];summary=plan.summary||{};
  plans=(await api('/api/plans')).plans||[];
  manifests=(await api('/api/manifests')).manifests||[];
  renderAll();
}
function collectRows(){return rows.map(r=>({id:r.id,approved:r.approved,category:r.category,topic:r.topic}))}
async function updateRow(id,patch){
  const row=rows.find(r=>String(r.id)===String(id)); if(!row)return;
  Object.assign(row,patch);
  const data=await api('/api/plan/rows',{method:'POST',body:JSON.stringify({rows:[{id,approved:row.approved,category:row.category,topic:row.topic}],force:false})});
  summary=data.summary;renderAll();
}
async function toggleRows(ids,approved,force=false){
  const updates=ids.map(id=>{const r=rows.find(x=>String(x.id)===String(id));return r?{id,approved,category:r.category,topic:r.topic}:null}).filter(Boolean);
  const dangerous=ids.some(id=>{const r=rows.find(x=>String(x.id)===String(id));return r&&rowDangerous(r)});
  if(approved && dangerous && !force){
    showConfirm('تأیید مورد حساس', 'بعضی موارد حساس یا نامشخص‌اند. فقط اگر خودت بررسی کرده‌ای تأیید کن.', async()=>toggleRows(ids,approved,true));
    return;
  }
  const data=await api('/api/plan/rows',{method:'POST',body:JSON.stringify({rows:updates,force})});
  if(data.rejected&&data.rejected.length) toastLog('چند مورد حساس بدون تأیید اجباری رد شد');
  const plan=await api('/api/plan');rows=plan.rows;summary=plan.summary;renderAll();
}
function showConfirm(title,text,action){$('modalTitle').textContent=title;$('modalText').textContent=text;modalAction=action;$('confirmModal').classList.add('open')}
$('modalCancel').onclick=()=>{$('confirmModal').classList.remove('open');modalAction=null};
$('modalOk').onclick=async()=>{$('confirmModal').classList.remove('open');if(modalAction)await modalAction();modalAction=null};
$('searchInput').addEventListener('input',ev=>{query=ev.target.value;page=1;renderRows()});
$('scanBtn').onclick=async()=>{
  const deep=$('deepInput').checked;
  const run=async()=>{
    try{
      $('scanBtn').disabled=true;setJobStatus('اسکن',true);
      const data=await api('/api/scan',{method:'POST',body:JSON.stringify({folder:$('folderInput').value,model:$('modelInput').value,threshold:$('thresholdInput').value,use_llm:$('llmInput').checked,deep})});
      activeJob=data.job.id;pollJob();
    }catch(e){toastLog(e.message);setJobStatus('خطا');$('scanBtn').disabled=false}
  };
  if(deep)showConfirm('اسکن عمیق','اسکن عمیق داخل پوشه‌ها را هم بررسی می‌کند. برای پروژه‌های فعال خطرناک‌تر است.',run);else run();
};
$('reloadBtn').onclick=refresh;
$('approveSafeBtn').onclick=()=>{
  const ids=filteredRows().slice((page-1)*pageSize,page*pageSize).filter(r=>r.kind==='file'&&!rowDangerous(r)).map(r=>r.id);
  if(ids.length)toggleRows(ids,true,true);
};
$('unapproveBtn').onclick=()=>{
  const ids=filteredRows().slice((page-1)*pageSize,page*pageSize).map(r=>r.id);
  if(ids.length)toggleRows(ids,false,true);
};
$('openPlanBtn').onclick=async()=>{
  try{await api('/api/plan/open',{method:'POST',body:JSON.stringify({plan:$('planSelect').value})});await refresh();toastLog('نقشه باز شد')}catch(e){toastLog(e.message)}
};
$('executeBtn').onclick=()=>showConfirm('انتقال واقعی',fa(summary.approved||0)+' فایل تأییدشده جابه‌جا می‌شود، نه کپی. پوشه‌ها و موارد حساس فقط با تأیید دستی تو منتقل می‌شوند.',async()=>{
  try{const data=await api('/api/execute',{method:'POST',body:JSON.stringify({confirm:true})});activeJob=data.job.id;setJobStatus('انتقال',true);pollJob()}catch(e){toastLog(e.message)}
});
$('undoBtn').onclick=()=>showConfirm('بازگرداندن','عملیات انتخاب‌شده برعکس می‌شود. اگر فایلها را بعداً دستی تغییر داده‌ای، برخی موارد ممکن است رد شوند.',async()=>{
  try{const data=await api('/api/undo',{method:'POST',body:JSON.stringify({confirm:true,manifest:selectedManifest})});activeJob=data.job.id;setJobStatus('undo',true);pollJob()}catch(e){toastLog(e.message)}
});
$('csvBtn').onclick=()=>{window.location='/api/download/csv?token='+encodeURIComponent(TOKEN)};
$('shutdownBtn').onclick=()=>showConfirm('خاموش کردن','سرور محلی بسته می‌شود. هیچ فایلی جابه‌جا نمی‌شود.',async()=>{try{await api('/api/shutdown',{method:'POST',body:'{}'});document.body.innerHTML='<div style="display:grid;place-items:center;min-height:100vh;font-size:28px;font-weight:900">خاموش شد</div>'}catch{}});
async function pollJob(){
  if(!activeJob)return;
  try{
    const data=await api('/api/job?id='+encodeURIComponent(activeJob));
    const job=data.job;
    $('logBox').innerHTML=(job.log||[]).slice().reverse().map(x=>`<div>[${x.time}] ${escapeHtml(x.text)}</div>`).join('');
    if(job.status==='running'){setJobStatus(job.title,true);setTimeout(pollJob,900)}
    else{
      setJobStatus(job.status==='done'?'تمام شد':'خطا');
      activeJob=null;$('scanBtn').disabled=false;
      toastLog(job.status==='done'?'عملیات تمام شد':'خطا: '+job.error);
      await refresh();
    }
  }catch(e){setTimeout(pollJob,1200)}
}
async function ping(){try{await api('/api/ping',{method:'POST',body:'{}'})}catch{}}
setInterval(ping,15000);
refresh().then(ping).catch(e=>{toastLog(e.message);setJobStatus('خطا')});
</script>
</body>
</html>
'''


def render_index() -> bytes:
    html = INDEX_HTML.replace("__TOKEN__", STATE.token)
    html = html.replace("__CATEGORIES__", json.dumps(ALL_PLAN_CATEGORIES, ensure_ascii=False))
    return html.encode("utf-8")


class OrganizerHandler(BaseHTTPRequestHandler):
    server_version = "Avenfold/0.4"

    def log_message(self, fmt, *args):
        return

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        return host in {"127.0.0.1", "localhost", "::1"}

    def _authorized(self) -> bool:
        if SECURITY.csrf_for(self._session()):
            STATE.last_ping = now()
            return True
        return False

    def _session(self) -> str:
        from http.cookies import SimpleCookie
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
            return cookie["avenfold_session"].value
        except (KeyError, ValueError):
            return ""

    def _secure_post(self) -> bool:
        origin = self.headers.get("Origin")
        if origin and origin != f"http://{self.headers.get('Host')}":
            return False
        csrf = SECURITY.csrf_for(self._session())
        return bool(csrf and hmac.compare_digest(csrf, self.headers.get("X-CSRF-Token", "")))

    def _auth_response(self, session: str, csrf: str) -> None:
        body = json.dumps({"authenticated": True, "configured": True, "csrf": csrf}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Set-Cookie", f"avenfold_session={session}; HttpOnly; SameSite=Strict; Path=/")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send(self, data, status: int = 200, content_type: str = "application/json; charset=utf-8"):
        if isinstance(data, (dict, list)):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        elif isinstance(data, str):
            body = data.encode("utf-8")
        else:
            body = data
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, message: str, status: int = 400):
        self._send({"error": message}, status=status)

    def _json_body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except Exception:
            length = 0
        if length <= 0:
            return {}
        if length > 2_000_000:
            raise ValueError("request too large")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            raise ValueError("invalid json")
        if not isinstance(data, dict):
            raise ValueError("json object expected")
        return data

    def do_GET(self):
        try:
            if not self._host_ok():
                self._error("forbidden host", 403)
                return
            parsed = urlparse(self.path)
            path = parsed.path
            if path == "/api/auth/status":
                STATE.last_ping = now()
                csrf = SECURITY.csrf_for(self._session())
                self._send({"configured": SECURITY.configured, "authenticated": bool(csrf), "csrf": csrf or ""})
                return
            if path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return
            if path in {"/", "/index.html", "/mark.svg"} or path.startswith("/assets/"):
                from .web_assets import get_asset
                data, mime = get_asset(path)
                if data is None:
                    self._error("Frontend not built: run npm run build in frontend/", 404)
                    return
                self._send(data, content_type=mime)
                return
            if not self._authorized():
                self._error("unauthorized", 401)
                return
            if path == "/api/download/csv":
                if not STATE.plan_csv or not Path(STATE.plan_csv).is_file():
                    self._error("csv not found", 404)
                    return
                data = Path(STATE.plan_csv).read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", f"attachment; filename=\"{Path(STATE.plan_csv).name}\"")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if path == "/api/state":
                self._send({
                    "folder": STATE.folder,
                    "model": STATE.model,
                    "plan_json": str(STATE.plan_json) if STATE.plan_json else "",
                    "plan_csv": str(STATE.plan_csv) if STATE.plan_csv else "",
                    "plan_source": STATE.plan_source,
                    "ollama": ollama_available(),
                })
                return
            if path == "/api/settings":
                self._send(SECURITY.public_settings())
                return
            if path == "/api/categories":
                self._send({"categories": ALL_PLAN_CATEGORIES})
                return
            if path == "/api/report":
                self._send(report_data())
                return
            if path == "/api/plan":
                self._send({"rows": STATE.rows, "summary": STATE.summary()})
                return
            if path == "/api/plans":
                self._send({"plans": list_plans()})
                return
            if path == "/api/manifests":
                self._send({"manifests": list_manifests()})
                return
            if path == "/api/job":
                job_id = parse_qs(parsed.query).get("id", [""])[0]
                job = STATE.jobs.get(job_id)
                if not job:
                    self._error("job not found", 404)
                    return
                self._send({"job": job})
                return
            self._error("not found", 404)
        except Exception as exc:
            self._error(str(exc), 500)

    def do_POST(self):
        try:
            if not self._host_ok():
                self._error("forbidden host", 403)
                return
            parsed = urlparse(self.path)
            path = parsed.path
            if path in {"/api/auth/setup", "/api/auth/login"}:
                origin = self.headers.get("Origin")
                if origin and origin != f"http://{self.headers.get('Host')}":
                    self._error("forbidden origin", 403)
                    return
                payload = self._json_body()
                if path.endswith("/setup"):
                    session, csrf = SECURITY.setup(str(payload.get("username", "")), str(payload.get("password", "")))
                else:
                    session, csrf = SECURITY.login(str(payload.get("username", "")), str(payload.get("password", "")), self.client_address[0])
                self._auth_response(session, csrf)
                return
            if not self._secure_post():
                self._error("unauthorized", 401)
                return
            payload = self._json_body()
            if path == "/api/auth/logout":
                SECURITY.logout(self._session())
                self._send({"ok": True})
                return
            if path == "/api/settings":
                settings = SECURITY.update_settings(payload)
                if settings["folder"]:
                    STATE.folder = settings["folder"]
                STATE.model = settings["model"]
                self._send(settings)
                return
            if path == "/api/ping":
                self._send({"ok": True})
                return
            if path == "/api/scan":
                job = start_scan(payload)
                self._send({"job": job})
                return
            if path == "/api/plan/open":
                self._send(open_plan(payload))
                return
            if path == "/api/plan/rows":
                self._send(update_rows(payload))
                return
            if path == "/api/execute":
                job = start_execute(payload)
                self._send({"job": job})
                return
            if path == "/api/undo":
                job = start_undo(payload)
                self._send({"job": job})
                return
            if path == "/api/shutdown":
                self._send({"ok": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            self._error("not found", 404)
        except Exception as exc:
            self._error(str(exc), 400)


def find_free_port(start: int = 8765, end: int = 8799) -> int:
    import socket
    for port in range(start, end + 1):
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return 0


def watchdog(server: ThreadingHTTPServer):
    # A windowed exe should not live forever after the browser is closed.
    while not STATE.shutdown_requested:
        time.sleep(5)
        if now() - STATE.last_ping > 150:
            STATE.shutdown_requested = True
            threading.Thread(target=server.shutdown, daemon=True).start()
            break


def serve(port: int = 0, open_browser: bool = True) -> tuple[ThreadingHTTPServer, int]:
    if not port:
        port = find_free_port()
    server = ThreadingHTTPServer(("127.0.0.1", port), OrganizerHandler)
    server.daemon_threads = True
    actual_port = server.server_address[1]
    threading.Thread(target=watchdog, args=(server,), daemon=True).start()
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(f"http://127.0.0.1:{actual_port}/")).start()
    return server, actual_port


def probe_existing_server(start: int = 8765, end: int = 8799) -> int:
    """Return the port of an already-running Avenfold server, or 0.

    Keeps double-clicks on the desktop shortcut from spawning parallel
    servers that fight over ports and plan files.
    """
    import http.client
    for port in range(start, end + 1):
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=0.6)
            conn.request("GET", "/api/auth/status")
            response = conn.getresponse()
            server_header = response.getheader("Server", "")
            response.read()
            conn.close()
            if response.status == 200 and server_header.startswith("Avenfold/"):
                return port
        except OSError:
            continue
    return 0


def main(port: int = 0, open_browser: bool = True) -> int:
    if os.environ.get("SMART_ORGANIZER_NO_BROWSER"):
        open_browser = False
    if not os.environ.get("AVENFOLD_ALLOW_MULTI"):
        existing = probe_existing_server()
        if existing:
            url = f"http://127.0.0.1:{existing}/"
            if open_browser:
                webbrowser.open(url)
            try:
                print(f"Avenfold already running: {url}")
            except Exception:
                pass
            return 0
    server, actual_port = serve(port=port, open_browser=open_browser)
    url = f"http://127.0.0.1:{actual_port}/"
    try:
        print(f"Avenfold web UI: {url}")
    except Exception:
        pass
    try:
        server.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
