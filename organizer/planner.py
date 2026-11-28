from __future__ import annotations

import csv
import json
import os
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterable

from .core import (
    ARCHIVE_EXTS,
    AUDIO_EXTS,
    CATEGORIES,
    CODE_EXTS,
    DEFAULT_OUTPUT_DIRNAME,
    IMAGE_EXTS,
    INSTALLER_EXTS,
    PRESENTATION_EXTS,
    VIDEO_EXTS,
    FileRecord,
    is_sensitive_name,
    sanitize_component,
    sha256_file,
)
from .extractors import extract_text
from .llm import classify_batch

DUPLICATE_CATEGORY = "00_تکراری‌ها"
ALL_PLAN_CATEGORIES = [DUPLICATE_CATEGORY] + CATEGORIES

KEYWORD_RULES = [
    ("01_اسناد_مالی_و_حقوقی", ["invoice", "contract", "agreement", "legal", "tax", "فاکتور", "قرارداد", "توافق", "حقوقی", "مالی", "حسابرسان", "سهامداری", "تامین مالی", "تأمین مالی", "بیمه", "صورت مالی", "صورت‌های مالی", "سود و زیان", "ترازنامه", "ریسک", "مدیریت ریسک", "دستورالعمل", "اساسنامه", "وکالتنامه", "کمیته", "مجامع", "حسابرسی", "بازرسی", "انتصابات", "تکالیف"]),
    ("02_گزارش‌ها_و_ارائه‌ها", ["report", "deck", "presentation", "slide", "board", "گزارش", "ارائه", "اسلاید", "مدیریتی", "هیئت مدیره", "هیات مدیره", "تحلیل", "پتروپالایش", "کدال"]),
    ("03_برند_و_هویت_بصری", ["brand", "logo", "brandbook", "banner", "visual identity", "برند", "لوگو", "برندبوک", "بنر", "هویت بصری", "کیفیت بصری", "catalog", "catalogue", "lookbook", "کاتالوگ", "لوک‌بوک"]),
    ("04_پروژه‌ها_و_کد", ["github", "python", "script", "source", "package.json", "docker", "backend", "frontend", "پروژه", "کد", "برنامه", "pgmarket", "rasa", "zibato", "almas", "رسا", "زیباتو", "الماس"]),
    ("05_آموزش_و_کتاب", ["book", "course", "tutorial", "education", "کتاب", "آموزش", "درس", "ریاضی", "فیزیک", "مدرسه", "جزوه", "علوم", "فصل"]),
    ("09_شخصی_و_خانواده", ["cv", "resume", "family", "personal", "رزومه", "شخصی", "خانواده", "تشکری", "tashakori"]),
]

STOP_WORDS = {
    "new", "final", "copy", "document", "file", "image", "photo", "screenshot", "untitled", "unknown",
    "نسخه", "جدید", "کپی", "فایل", "عکس", "تصویر", "اسناد", "document",
    "report", "invoice", "contract", "presentation", "slide", "deck", "book", "brand", "banner", "logo",
    "گزارش", "فاکتور", "قرارداد", "ارائه", "اسلاید", "کتاب", "برند",
}


def infer_topic(filename: str, fallback: str = "نامشخص") -> str:
    stem = Path(filename).stem
    stem = re.sub(r"[0-9a-fA-F]{8}-[0-9a-fA-F-]{20,}", " ", stem)
    stem = re.sub(r"(?:19|20)[0-9]{2}[-_.]?[0-9]{0,2}[-_.]?[0-9]{0,2}", " ", stem)
    stem = re.sub(r"1[34][0-9]{2}[-_.]?[0-9]{0,2}[-_.]?[0-9]{0,2}", " ", stem)
    stem = re.sub(r"[()_\[\].,؛،:+]+", " ", stem)
    tokens = re.findall(r"[A-Za-z0-9؀-ۿ]+", stem, flags=re.UNICODE)
    useful = []
    for token in tokens:
        low = token.lower()
        if low in STOP_WORDS or token in STOP_WORDS:
            continue
        if low.isdigit() or re.fullmatch(r"[0-9a-fA-F]{6,}", low):
            continue
        if len(token) < 2:
            continue
        if token not in useful:
            useful.append(token)
    if useful:
        return sanitize_component(" ".join(useful[:3]), fallback, 45)
    return fallback

def rule_classify(rec: FileRecord, excerpt: str = "") -> dict:
    haystack = f"{rec.parent}/{rec.name}".lower()
    excerpt_l = (excerpt or "")[:500].lower()
    ext = rec.ext.lower()

    if is_sensitive_name(rec.name) or is_sensitive_name(rec.rel):
        return {
            "category": "10_محرمانه_و_کلیدها",
            "topic": "کلیدها و دسترسی‌ها",
            "confidence": 0.98,
            "reason": "نام فایل نشان‌دهنده محرمانه یا دسترسی است",
        }

    for category, words in KEYWORD_RULES:
        hits = [w for w in words if w.lower() in haystack]
        if hits:
            topic = infer_topic(rec.name)
            if "almas" in haystack or "الماس" in haystack:
                topic = "برند الماس" if category == "03_برند_و_هویت_بصری" else "الماس"
            elif "zibato" in haystack or "زیباتو" in haystack:
                topic = "زیباتو"
            elif "rasa" in haystack or "رسا" in haystack:
                topic = "رسا"
            elif "pgmarket" in haystack:
                topic = "PGMarket"
            elif "saipa" in haystack or "سایپا" in haystack:
                topic = "سایپا"
            elif "sepah" in haystack or "سپه" in haystack:
                topic = "گروه مالی سپه"
            elif "eghlid" in haystack or "اقلید" in haystack:
                topic = "ستاره اقلید"
            return {
                "category": category,
                "topic": topic,
                "confidence": 0.82 if len(hits) == 1 else 0.9,
                "reason": "کلیدواژه معنادار در نام فایل دیده شد",
            }

    if ext in PRESENTATION_EXTS:
        return {"category": "02_گزارش‌ها_و_ارائه‌ها", "topic": infer_topic(rec.name), "confidence": 0.68, "reason": "فایل ارائه است"}

    if excerpt_l:
        for category, words in KEYWORD_RULES:
            hits = [w for w in words if w.lower() in excerpt_l]
            if hits:
                confidence = 0.66 if len(hits) == 1 else 0.72
                return {"category": category, "topic": infer_topic(rec.name), "confidence": confidence, "reason": "شواهد موضوعی در متن یا فهرست داخلی فایل دیده شد"}

    if ext in INSTALLER_EXTS:
        return {"category": "07_نرم‌افزار_و_نصب‌کننده", "topic": infer_topic(rec.name, "نصب ابزار"), "confidence": 0.96, "reason": "پسوند نصب‌کننده است"}
    if ext in ARCHIVE_EXTS:
        return {"category": "08_فشرده‌سازی_و_نسخه‌پشتیبان", "topic": infer_topic(rec.name, "آرشیو"), "confidence": 0.94, "reason": "فایل فشرده یا آرشیو است"}
    if ext in AUDIO_EXTS or ext in VIDEO_EXTS:
        return {"category": "06_رسانه_و_تصویر", "topic": "صوت و ویدیو", "confidence": 0.9, "reason": "پسوند رسانه است"}
    if ext in IMAGE_EXTS:
        topic = infer_topic(rec.name, "تصاویر نامشخص")
        return {"category": "06_رسانه_و_تصویر", "topic": topic, "confidence": 0.66, "reason": "نوع فایل تصویر است؛ موضوع دقیق از نام مشخص می‌شود"}
    if ext in CODE_EXTS or rec.name in {"package.json", "Dockerfile", "docker-compose.yml"}:
        return {"category": "04_پروژه‌ها_و_کد", "topic": infer_topic(rec.name, "کد و اسکریپت"), "confidence": 0.74, "reason": "فایل کد یا پیکربندی است"}
    return {"category": "99_نامشخص_و_بازبینی", "topic": infer_topic(rec.name), "confidence": 0.35, "reason": "شواهد کافی برای دسته‌بندی نیست"}


def _target_rel(row: dict) -> str:
    category = sanitize_component(row.get("category") or "99_نامشخص_و_بازبینی")
    topic = sanitize_component(row.get("topic") or "", "", 60)
    parts = [category]
    if topic and topic != "نامشخص":
        parts.append(topic)
    return "/".join(parts)


def directory_evidence(path: str | Path, max_entries: int = 90) -> str:
    """Collect bounded filename evidence from a folder without reading file contents."""
    root = Path(path)
    parts = []
    skip = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".cache"}
    try:
        for current, dirs, files in os.walk(root, topdown=True, followlinks=False):
            current_path = Path(current)
            depth = len(current_path.relative_to(root).parts)
            dirs[:] = [d for d in dirs if d not in skip and not d.startswith(".")]
            if depth >= 2:
                dirs[:] = []
            for d in dirs[:12]:
                parts.append("dir " + d)
            for f in files[:25]:
                if not f.startswith("."):
                    parts.append("file " + f)
            if len(parts) >= max_entries:
                break
    except Exception:
        return ""
    return chr(10).join(parts[:max_entries])


SECRET_CONTENT_RE = re.compile(
    r"(BEGIN [A-Z ]*PRIVATE KEY|api[_ -]?key\s*[:=]|secret[_ -]?key\s*[:=]|"
    r"password\s*[:=]|passwd\s*[:=]|access[_ -]?token\s*[:=])",
    re.IGNORECASE,
)


def looks_like_secret_content(text: str) -> bool:
    return bool(text and SECRET_CONTENT_RE.search(text[:4000]))


HEAVY_EXTS = {".pdf", ".docx", ".xlsx", ".xlsm", ".xltx", ".xltm", ".pptx", ".doc", ".xls", ".ppt"}


def _initial_row(idx: int, rec: FileRecord, extract_max_chars: int, light: bool = False) -> dict:
    # Cloud scans classify from filename + extension only, so parsing heavy binary
    # documents (PDF/Office) is pure cost: minutes of CPU for zero classification gain.
    # Cheap plain-text extraction stays, because it feeds secret-content detection.
    skip_heavy = light and rec.kind == "file" and rec.ext.lower() in HEAVY_EXTS
    extraction = extract_text(rec.path, max_chars=extract_max_chars) if rec.kind == "file" and not skip_heavy else None
    excerpt = extraction.text if extraction else ("" if rec.kind == "file" else directory_evidence(rec.path))
    secret_content = rec.kind == "file" and looks_like_secret_content(excerpt)
    if secret_content:
        excerpt = ""
    base = rule_classify(rec, excerpt)
    if secret_content:
        base = {
            "category": "10_محرمانه_و_کلیدها",
            "topic": "کلیدها و دسترسی‌ها",
            "confidence": 0.99,
            "reason": "الگوی احتمالی رمز یا کلید در متن دیده شد؛ محتوا ثبت نشد",
        }
    row = {
        "id": idx,
        "kind": rec.kind,
        "source": rec.rel,
        "name": rec.name,
        "parent": rec.parent,
        "ext": rec.ext,
        "size": rec.size,
        "category": base["category"],
        "rule_category": base["category"],
        "topic": base["topic"],
        "confidence": float(base["confidence"]),
        "reason": base["reason"],
        "suggested_stem": Path(rec.name).stem,
        "action": "manual_review" if rec.kind == "dir" else "organize",
        "approved": False,
        "extraction_status": "sensitive_content" if secret_content else (extraction.status if extraction else ("skipped_fast_scan" if rec.kind == "file" else "directory_listing")),
        "evidence": excerpt[:350],
        "sha256": "",
        "duplicate_of": "",
        "duplicate_group": "",
        "similar_to": "",
        "similarity": "",
    }
    if rec.kind == "dir":
        row["reason"] = str(row.get("reason") or "پوشه است") + "؛ پوشه فقط بعد از تأیید دستی در CSV جابه‌جا می‌شود"
    return row


def _description_score(path: str) -> int:
    stem = Path(path).stem.lower()
    score = 0
    if re.fullmatch(r"[0-9a-f\-]{20,}", stem):
        score -= 4
    if re.fullmatch(r"\d+", stem):
        score -= 3
    if any(x in stem for x in ["copy", "copy of", "کپی", "final", "new"]):
        score -= 1
    score += min(len(stem) // 12, 3)
    return score


def detect_exact_duplicates(rows: list[dict], root: str | Path) -> int:
    """Detect byte-identical files. Canonical stays in semantic category; others go to 00_تکراری‌ها."""
    by_size: dict[int, list[dict]] = defaultdict(list)
    for row in rows:
        # Zero-byte files are empty placeholders, not meaningful byte-level duplicates.
        if row.get("kind") == "file" and int(row.get("size") or 0) > 0:
            by_size[int(row.get("size") or 0)].append(row)

    group_no = 0
    duplicate_count = 0
    for size, group in by_size.items():
        if len(group) < 2:
            continue
        by_hash: dict[str, list[dict]] = defaultdict(list)
        for row in group:
            try:
                digest = sha256_file(Path(root) / row["source"])
            except Exception:
                digest = ""
            row["sha256"] = digest
            if digest:
                by_hash[digest].append(row)
        for digest, same in by_hash.items():
            if len(same) < 2:
                continue
            group_no += 1
            same.sort(key=lambda r: (-_description_score(r["source"]), len(Path(r["source"]).parts), r["source"].lower()))
            canonical = same[0]
            for dup in same[1:]:
                dup["duplicate_of"] = canonical["source"]
                dup["duplicate_group"] = f"dup-{group_no}"
                dup["category"] = DUPLICATE_CATEGORY
                dup["topic"] = "فایل‌های تکراری"
                dup["confidence"] = 1.0
                dup["reason"] = f"نسخه بایت‌به‌بایت تکراری از {canonical['name']}"
                dup["action"] = "organize"
                duplicate_count += 1
    return duplicate_count


def llm_category_supported(row: dict, category: str) -> bool:
    """Validate an LLM category with independent filename/content evidence.

    The local model is advisory. It may not invent a semantic category merely
    because it is confident; at least one deterministic signal must support it.
    """
    if category == "99_نامشخص_و_بازبینی":
        return False
    ext = row.get("ext", "").lower()
    evidence = f"{row.get('parent', '')}/{row.get('name', '')} {row.get('evidence', '')}".lower()
    if category == "06_رسانه_و_تصویر":
        return ext in IMAGE_EXTS or ext in AUDIO_EXTS or ext in VIDEO_EXTS or any(w in evidence for w in ["image", "photo", "video", "audio", "تصویر", "عکس", "ویدیو", "صوت"])
    if category == "07_نرم‌افزار_و_نصب‌کننده":
        return ext in INSTALLER_EXTS or ext == ".lnk" or any(w in evidence for w in ["setup", "install", "installer", "نصب", "نصب‌کننده"])
    if category == "08_فشرده‌سازی_و_نسخه‌پشتیبان":
        return ext in ARCHIVE_EXTS or any(w in evidence for w in ["backup", "archive", "zip", "پشتیبان", "آرشیو", "فشرده"])
    if category == "10_محرمانه_و_کلیدها":
        return is_sensitive_name(row.get("name", "")) or row.get("extraction_status") in {"sensitive", "sensitive_content"}
    if category == "04_پروژه‌ها_و_کد":
        return ext in CODE_EXTS or any(w in evidence for w in ["github", "python", "script", "source", "package.json", "docker", "backend", "frontend", "کد", "برنامه‌نویسی", "پروژه"])
    for cat, words in KEYWORD_RULES:
        if cat == category:
            return any(w.lower() in evidence for w in words)
    return False


def llm_category_structurally_possible(row: dict, category: str) -> bool:
    """Cheap impossibility filter for any provider: a .docx can never be media,
    a .pdf is never an installer, regardless of what any model claims."""
    ext = row.get("ext", "").lower()
    if category == "06_رسانه_و_تصویر":
        return ext in IMAGE_EXTS or ext in AUDIO_EXTS or ext in VIDEO_EXTS
    if category == "07_نرم‌افزار_و_نصب‌کننده":
        return ext in INSTALLER_EXTS or ext == ".lnk"
    if category == "08_فشرده‌سازی_و_نسخه‌پشتیبان":
        return ext in ARCHIVE_EXTS
    return True


def apply_llm_classification(
    rows: list[dict], model: str, max_files: int = 40, batch_size: int = 0,
    log=print, provider: str = "ollama", base_url: str = "", api_key: str = "",
    progress=None,
) -> int:
    eligible = []
    for row in rows:
        if row.get("kind") != "file" or row.get("duplicate_of"):
            continue
        if row.get("category") == "10_محرمانه_و_کلیدها":
            continue
        # Filename-first strategy: strong rule matches do not need expensive CPU inference.
        # Cloud models are fast and accurate enough to review everything.
        if provider == "ollama" and row.get("confidence", 0) >= 0.70:
            continue
        # Local text LLMs cannot inspect image/video pixels here; media type is already known.
        if row.get("ext") in IMAGE_EXTS or row.get("ext") in AUDIO_EXTS or row.get("ext") in VIDEO_EXTS:
            continue
        # Do not let the model invent meaning for empty/corrupt files with generic names.
        if row.get("extraction_status") in {"empty", "error", "unsupported"} and row.get("topic") in {"", "نامشخص"}:
            continue
        eligible.append(row)
        if len(eligible) >= max_files:
            break

    if not batch_size:
        batch_size = 8 if provider == "ollama" else 25
    eligible.sort(key=lambda r: (float(r.get("confidence", 0)), r.get("ext", ""), r.get("name", "").lower()))
    batches = []
    for start in range(0, len(eligible), batch_size):
        batch_rows = eligible[start:start + batch_size]
        items = [{
            "id": r["id"], "kind": r["kind"], "name": r["name"], "parent": r["parent"],
            "ext": r["ext"], "size": r["size"], "excerpt": r.get("evidence", ""),
        } for r in batch_rows]
        batches.append((start, batch_rows, items))

    if progress:
        progress("ai", 0, len(batches))

    def fetch(items):
        try:
            return classify_batch(items, model=model, provider=provider, base_url=base_url, api_key=api_key)
        except Exception as exc:
            log(f"LLM batch failed: {exc}")
            return []

    if provider == "ollama":
        all_results = []
        for bi, (_, _, items) in enumerate(batches, start=1):
            results = fetch(items)
            all_results.append(results)
            if progress:
                progress("ai", bi, len(batches))
            if not results:
                break
    else:
        # Cloud APIs handle concurrency well; parallel workers cut scan time sharply.
        from concurrent.futures import as_completed
        all_results = [None] * len(batches)
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = {pool.submit(fetch, b[2]): i for i, b in enumerate(batches)}
            done_batches = 0
            for fut in as_completed(futures):
                all_results[futures[fut]] = fut.result()
                done_batches += 1
                if progress:
                    progress("ai", done_batches, len(batches))

    changed = 0
    for (start, batch_rows, items), results in zip(batches, all_results):
        if not results and provider == "ollama":
            continue
        by_id = {int(x.get("id", -1)): x for x in results if str(x.get("id", "")).lstrip("-").isdigit()}
        for row in batch_rows:
            result = by_id.get(row["id"])
            if not result:
                continue
            category = str(result.get("category") or "")
            if category not in CATEGORIES:
                continue
            try:
                confidence = max(0.0, min(0.9, float(result.get("confidence", 0))))
            except Exception:
                confidence = 0.0
            # The LLM may refine, but cannot downgrade or override strong filename evidence.
            if confidence < 0.55 and row.get("confidence", 0) >= 0.75:
                continue
            rule_locked = row.get("rule_category") not in {None, "99_نامشخص_و_بازبینی"} and row.get("confidence", 0) >= 0.55
            if rule_locked and category != row.get("rule_category"):
                category = row["rule_category"]
            # An uncertain or over-conservative LLM must not erase a reasonable rule-based category.
            if category == "99_نامشخص_و_بازبینی" and row.get("category") != "99_نامشخص_و_بازبینی" and row.get("confidence", 0) >= 0.55:
                continue
            # Two-level validation of model output:
            # - structural impossibilities (a .docx called "media") are rejected for every provider;
            # - the strict keyword-overlap guard additionally applies to the weak local model only.
            if not rule_locked and category != "99_نامشخص_و_بازبینی" and not llm_category_structurally_possible(row, category):
                continue
            if provider == "ollama" and not rule_locked and category != "99_نامشخص_و_بازبینی" and not llm_category_supported(row, category):
                continue
            row["category"] = category
            if not rule_locked or row.get("topic") in {"", "نامشخص"}:
                row["topic"] = sanitize_component(str(result.get("topic") or row["topic"]), row["topic"], 60)
            stem = str(result.get("suggested_stem") or "").strip()
            if stem:
                row["suggested_stem"] = sanitize_component(stem, row["suggested_stem"], 100)
            row["confidence"] = max(confidence, min(0.95, row.get("confidence", 0) + 0.05))
            reason = str(result.get("reason") or "").strip()
            if reason:
                row["reason"] = reason[:120]
            changed += 1
        log(f"LLM classified batch {start // batch_size + 1}: {len(results)} items")
    return changed


def _norm_for_similarity(name: str) -> str:
    stem = Path(name).stem.lower()
    stem = re.sub(r"[0-9a-f]{8}-[0-9a-f-]{20,}", " ", stem)
    stem = re.sub(r"(?:19|20)[0-9]{2}[-_.]?[0-9]{0,2}[-_.]?[0-9]{0,2}", " ", stem)
    stem = re.sub(r"\b(?:copy|final|new|untitled|document)\b", " ", stem)
    stem = re.sub(r"[^\w\u0600-\u06FF]+", " ", stem)
    return re.sub(r"\s+", " ", stem).strip()


def detect_similar_filenames(rows: list[dict], threshold: float = 94.0) -> int:
    """Flag possible duplicate/versioned files for review using RapidFuzz.

    This never overrides exact-content logic; it only adds review evidence because
    similar names may be legitimate versions rather than duplicates.
    """
    try:
        from rapidfuzz import fuzz
    except Exception:
        return 0
    files = [r for r in rows if r.get("kind") == "file" and not r.get("duplicate_of")]
    flagged = 0
    for i, a in enumerate(files):
        na = _norm_for_similarity(a["name"])
        if not na:
            continue
        best = None
        best_score = 0.0
        for b in files[i + 1:]:
            if a.get("ext") != b.get("ext"):
                continue
            nb = _norm_for_similarity(b["name"])
            if not nb:
                continue
            score = fuzz.token_set_ratio(na, nb)
            size_a = int(a.get("size") or 0)
            size_b = int(b.get("size") or 0)
            if size_a and size_b:
                ratio = min(size_a, size_b) / max(size_a, size_b)
            else:
                ratio = 1.0 if size_a == size_b else 0.0
            # Size similarity is a guardrail, not proof.
            if ratio < 0.5:
                score -= 12
            if score > best_score:
                best_score = score
                best = b
        if best is not None and best_score >= threshold:
            a["similar_to"] = best["source"]
            a["similarity"] = round(best_score, 1)
            if "similar_files" not in a.get("reason", ""):
                a["reason"] = (a.get("reason", "") + "؛ نام بسیار مشابه با فایل دیگر").strip("؛")
            flagged += 1
    return flagged


def build_plan(
    records: list[FileRecord],
    root: str | Path,
    use_llm: bool = True,
    model: str = "qwen2.5-coder:7b",
    threshold: float = 0.65,
    max_llm_files: int = 40,
    extract_max_chars: int = 1800,
    log=print,
    provider: str = "ollama",
    base_url: str = "",
    api_key: str = "",
    progress=None,
) -> list[dict]:
    light = use_llm and provider != "ollama"
    if light:
        log("Fast cloud scan: heavy document parsing skipped; filenames carry the signal")
    rows = []
    total_records = len(records)
    with ThreadPoolExecutor(max_workers=6) as pool:
        for row in pool.map(lambda a: _initial_row(a[0], a[1], extract_max_chars, light), enumerate(records, start=1)):
            rows.append(row)
            if progress:
                progress("extract", len(rows), total_records)
            if len(rows) % 100 == 0:
                log(f"Scanned metadata/content for {len(rows)} items")

    if progress:
        progress("duplicates", 0, 1)
    dup_count = detect_exact_duplicates(rows, root)
    if progress:
        progress("duplicates", 1, 1)
    if dup_count:
        log(f"Exact duplicates found: {dup_count}")
    similar_count = detect_similar_filenames(rows)
    if similar_count:
        log(f"Similar filename warnings: {similar_count}")

    llm_changed = 0
    if use_llm:
        llm_changed = apply_llm_classification(
            rows, model=model, max_files=max_llm_files, log=log,
            provider=provider, base_url=base_url, api_key=api_key,
            progress=progress,
        )
        log(f"LLM refined {llm_changed} items")

    for row in rows:
        if row.get("kind") == "dir":
            if row.get("category") != "99_نامشخص_و_بازبینی" and float(row.get("confidence", 0)) >= threshold:
                row["action"] = "organize"
            else:
                row["action"] = "manual_review"
            row["approved"] = False
        elif row.get("category") == "10_محرمانه_و_کلیدها" or row.get("rule_category") == "10_محرمانه_و_کلیدها":
            row["approved"] = False
            row["action"] = "manual_review"
        elif row.get("duplicate_of"):
            row["approved"] = True
            row["action"] = "organize"
        elif row.get("category") == "99_نامشخص_و_بازبینی":
            row["approved"] = False
            row["action"] = "manual_review"
        elif float(row.get("confidence", 0)) >= threshold:
            row["approved"] = True
            row["action"] = "organize"
        else:
            row["approved"] = False
            row["action"] = "manual_review"
            row["category"] = "99_نامشخص_و_بازبینی"

        target_dir = _target_rel(row)
        if row.get("duplicate_of"):
            # Keep enough original context to make duplicate review understandable.
            parent = sanitize_component(row.get("parent") or "ریشه", "ریشه", 80)
            target_dir = f"{DUPLICATE_CATEGORY}/{parent}"
        row["target_dir"] = target_dir
        row["target_name"] = row["name"]
        row["target_rel"] = f"{target_dir}/{row['name']}"
    return rows


PLAN_FIELDS = [
    "id", "kind", "action", "approved", "source", "target_dir", "target_name", "target_rel",
    "category", "rule_category", "topic", "confidence", "reason", "name", "parent", "ext", "size",
    "suggested_stem", "extraction_status", "duplicate_of", "duplicate_group", "similar_to", "similarity", "sha256", "evidence",
]


def write_plan(rows: list[dict], json_path: str | Path, csv_path: str | Path | None = None) -> tuple[Path, Path]:
    json_path = Path(json_path)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    if csv_path is None:
        csv_path = json_path.with_suffix(".csv")
    csv_path = Path(csv_path)
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=PLAN_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return json_path, csv_path


def load_plan(path: str | Path) -> list[dict]:
    p = Path(path)
    if p.suffix.lower() == ".json":
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("Plan JSON must contain a list")
        return data
    if p.suffix.lower() == ".csv":
        with open(p, "r", encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
        for row in rows:
            row["approved"] = str(row.get("approved", "")).strip().lower() in {"1", "true", "yes", "y", "بله"}
            try:
                row["confidence"] = float(row.get("confidence") or 0)
            except Exception:
                row["confidence"] = 0.0
            try:
                row["size"] = int(row.get("size") or 0)
            except Exception:
                row["size"] = 0
        return rows
    raise ValueError("Plan must be .json or .csv")


def summarize_plan(rows: list[dict]) -> dict:
    by_category = defaultdict(int)
    approved = 0
    duplicates = 0
    manual = 0
    files = 0
    for row in rows:
        by_category[row.get("category", "?")] += 1
        if row.get("kind") == "file":
            files += 1
        if row.get("approved") in {True, "True", "true", "1", "yes"}:
            approved += 1
        if row.get("duplicate_of"):
            duplicates += 1
        if row.get("action") == "manual_review":
            manual += 1
    return {
        "items": len(rows),
        "files": files,
        "approved": approved,
        "needs_review": len(rows) - approved,
        "duplicates": duplicates,
        "manual_review": manual,
        "by_category": dict(sorted(by_category.items())),
    }
