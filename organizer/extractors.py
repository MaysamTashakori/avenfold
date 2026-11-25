from __future__ import annotations

import csv
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .core import AUDIO_EXTS, IMAGE_EXTS, SHEET_EXTS, TEXT_EXTS, VIDEO_EXTS, is_sensitive_name, normalize_text


@dataclass
class Extraction:
    text: str
    status: str
    detail: str = ""


def _clip(text: str, max_chars: int) -> str:
    return normalize_text(text)[:max_chars]


def _read_text_file(path: Path, max_chars: int) -> str:
    raw = path.read_bytes()[:256 * 1024]
    for enc in ("utf-8", "utf-8-sig", "cp1256", "cp1252", "latin-1"):
        try:
            return _clip(raw.decode(enc, errors="strict"), max_chars)
        except UnicodeDecodeError:
            pass
    return _clip(raw.decode("utf-8", errors="ignore"), max_chars)


def _extract_pdf(path: Path, max_chars: int) -> str:
    from pypdf import PdfReader
    reader = PdfReader(str(path), strict=False)
    if getattr(reader, "is_encrypted", False):
        try:
            reader.decrypt("")
        except Exception:
            return ""
    chunks = []
    for page in reader.pages[:5]:
        try:
            chunks.append(page.extract_text() or "")
        except Exception:
            pass
        if sum(len(x) for x in chunks) >= max_chars * 2:
            break
    return _clip("\n".join(chunks), max_chars)


def _extract_docx(path: Path, max_chars: int) -> str:
    from docx import Document
    doc = Document(str(path))
    parts = [p.text for p in doc.paragraphs[:160] if p.text]
    for table in doc.tables[:5]:
        for row in table.rows[:20]:
            parts.append(" | ".join(cell.text for cell in row.cells))
    return _clip("\n".join(parts), max_chars)


def _extract_xlsx(path: Path, max_chars: int) -> str:
    from openpyxl import load_workbook
    wb = load_workbook(str(path), read_only=True, data_only=True)
    parts = []
    for sheet in wb.worksheets[:3]:
        parts.append(f"sheet: {sheet.title}")
        for row in sheet.iter_rows(min_row=1, max_row=30, max_col=12, values_only=True):
            vals = [str(v) for v in row if v is not None]
            if vals:
                parts.append(" | ".join(vals))
    wb.close()
    return _clip("\n".join(parts), max_chars)


def _extract_csv(path: Path, max_chars: int) -> str:
    text = path.read_text(encoding="utf-8-sig", errors="ignore")[:128 * 1024]
    rows = []
    for idx, row in enumerate(csv.reader(text.splitlines())):
        if idx >= 35:
            break
        rows.append(" | ".join(row[:12]))
    return _clip("\n".join(rows), max_chars)



def _extract_xls(path: Path, max_chars: int) -> str:
    raw_start = path.read_bytes()[:512]
    lowered = raw_start.lower()
    if b"<html" in lowered or b"<table" in lowered:
        raw = path.read_bytes()[:256 * 1024]
        text = raw.decode("utf-8", errors="ignore")
        text = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", text, flags=re.I)
        text = re.sub(r"<[^>]+>", " ", text)
        return _clip(text, max_chars)
    try:
        import xlrd
        book = xlrd.open_workbook(str(path), on_demand=True)
        parts = []
        for sheet_name in book.sheet_names()[:3]:
            sheet = book.sheet_by_name(sheet_name)
            parts.append(f"sheet: {sheet.name}")
            for row_idx in range(min(30, sheet.nrows)):
                vals = []
                for cell in sheet.row_values(row_idx)[:12]:
                    if cell not in ("", None):
                        vals.append(str(cell))
                if vals:
                    parts.append(" | ".join(vals))
        book.release_resources()
        return _clip("\n".join(parts), max_chars)
    except Exception:
        return ""


def _extract_pptx(path: Path, max_chars: int) -> str:
    try:
        from pptx import Presentation
        prs = Presentation(str(path))
        parts = []
        for slide in prs.slides[:12]:
            for shape in slide.shapes:
                if hasattr(shape, "text") and shape.text:
                    parts.append(shape.text)
        text = _clip(chr(10).join(parts), max_chars)
        if text:
            return text
    except Exception:
        pass
    # Fallback: PPTX is a ZIP of XML files; read slide text nodes directly.
    try:
        parts = []
        with zipfile.ZipFile(path) as zf:
            slide_names = sorted(n for n in zf.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml"))[:15]
            for name in slide_names:
                xml = zf.read(name)[:512 * 1024].decode("utf-8", errors="ignore")
                parts.extend(re.findall(r"<a:t[^>]*>([^<]*)</a:t>", xml))
        text = re.sub(r"<[^>]+>", " ", chr(10).join(parts))
        return _clip(text, max_chars)
    except Exception:
        return ""


def _extract_archive_listing(path: Path, max_chars: int) -> str:
    try:
        if not zipfile.is_zipfile(path):
            return ""
        parts = []
        with zipfile.ZipFile(path) as zf:
            for info in zf.infolist()[:80]:
                if info.is_dir():
                    continue
                parts.append(info.filename)
        return _clip(chr(10).join(parts), max_chars)
    except Exception:
        return ""

def _extract_image_metadata(path: Path, max_chars: int) -> str:
    from PIL import Image
    with Image.open(path) as img:
        parts = [f"image {img.width}x{img.height} {img.mode}"]
        try:
            exif = img.getexif()
            for tag_id in (306, 36867, 36868, 271, 272):
                if tag_id in exif:
                    parts.append(str(exif.get(tag_id)))
        except Exception:
            pass
    return _clip(" ".join(parts), max_chars)


def extract_text(path: str | Path, max_chars: int = 2200) -> Extraction:
    p = Path(path)
    if is_sensitive_name(p.name):
        return Extraction("", "sensitive", "content not read because filename looks sensitive")
    ext = p.suffix.lower()
    try:
        if ext in TEXT_EXTS:
            text = _read_text_file(p, max_chars)
            if ext in {".html", ".htm"}:
                text = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", text, flags=re.I)
                text = re.sub(r"<[^>]+>", " ", text)
                text = _clip(text, max_chars)
            return Extraction(text, "ok" if text else "empty")
        if ext == ".pdf":
            text = _extract_pdf(p, max_chars)
            return Extraction(text, "ok" if text else "empty")
        if ext == ".docx":
            text = _extract_docx(p, max_chars)
            return Extraction(text, "ok" if text else "empty")
        if ext in {".xlsx", ".xlsm", ".xltx", ".xltm"}:
            text = _extract_xlsx(p, max_chars)
            return Extraction(text, "ok" if text else "empty")
        if ext in {".csv", ".tsv"}:
            text = _extract_csv(p, max_chars)
            return Extraction(text, "ok" if text else "empty")
        if ext == ".pptx":
            text = _extract_pptx(p, max_chars)
            return Extraction(text, "ok" if text else "empty")
        if ext in IMAGE_EXTS:
            return Extraction(_extract_image_metadata(p, max_chars), "metadata")
        if ext in AUDIO_EXTS or ext in VIDEO_EXTS:
            return Extraction(f"media file {ext} size={p.stat().st_size}", "metadata")
        if ext in {".zip", ".xmind", ".skill"}:
            text = _extract_archive_listing(p, max_chars)
            return Extraction(text, "listing" if text else "empty")
        if ext == ".xls":
            text = _extract_xls(p, max_chars)
            return Extraction(text, "ok" if text else "empty")
        if ext in SHEET_EXTS:
            return Extraction("", "unsupported", "legacy spreadsheet extraction not enabled")
        return Extraction("", "unsupported")
    except Exception as exc:
        return Extraction("", "error", str(exc)[:300])
