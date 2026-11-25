from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, asdict
from pathlib import Path

APP_NAME = "Smart File Organizer"
DEFAULT_MODEL = "qwen2.5:3b"
DEFAULT_OUTPUT_DIRNAME = "__مرتب‌شده"

CATEGORIES = [
    "01_اسناد_مالی_و_حقوقی",
    "02_گزارش‌ها_و_ارائه‌ها",
    "03_برند_و_هویت_بصری",
    "04_پروژه‌ها_و_کد",
    "05_آموزش_و_کتاب",
    "06_رسانه_و_تصویر",
    "07_نرم‌افزار_و_نصب‌کننده",
    "08_فشرده‌سازی_و_نسخه‌پشتیبان",
    "09_شخصی_و_خانواده",
    "10_محرمانه_و_کلیدها",
    "99_نامشخص_و_بازبینی",
]

TEXT_EXTS = {
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".yaml", ".yml",
    ".xml", ".html", ".htm", ".py", ".js", ".ts", ".tsx", ".jsx", ".css",
    ".sql", ".log", ".ini", ".cfg", ".toml",
}
DOC_EXTS = {".pdf", ".docx", ".doc", ".rtf", ".odt"}
SHEET_EXTS = {".xlsx", ".xlsm", ".xltx", ".xltm", ".xls", ".csv", ".tsv"}
PRESENTATION_EXTS = {".pptx", ".ppt", ".odp"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".heic", ".svg"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv"}
ARCHIVE_EXTS = {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"}
INSTALLER_EXTS = {".exe", ".msi", ".msix", ".dmg", ".pkg", ".deb", ".rpm"}
CODE_EXTS = {
    ".py", ".js", ".ts", ".tsx", ".jsx", ".css", ".scss",
    ".sql", ".sh", ".bat", ".ps1", ".java", ".cs", ".cpp", ".c", ".go", ".rs", ".php",
}

SENSITIVE_RE = re.compile(
    r"(secret|password|passwd|recovery|token|credential|private[_ -]?key|api[_ -]?key|"
    r"client_secret|\.ovpn$|wireguard|ssh|github-recovery|backup codes|"
    r"رمز|کلید|محرمانه|شناسنامه|کارت ملی)",
    re.IGNORECASE,
)

INVALID_FILENAME_CHARS = r'<>:"/\|?*'


def is_sensitive_name(name: str) -> bool:
    return bool(SENSITIVE_RE.search(name or ""))


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    return re.sub(r"\s+", " ", text).strip()


def sanitize_component(value: str, default: str = "نامشخص", max_len: int = 80) -> str:
    value = normalize_text(value)
    for ch in INVALID_FILENAME_CHARS:
        value = value.replace(ch, "-")
    value = re.sub(r"[\x00-\x1f]", "", value)
    value = re.sub(r"\s+", " ", value).strip(" .")
    if not value:
        value = default
    return value[:max_len].strip(" .") or default


def split_category(category: str) -> tuple[str, str]:
    if category in CATEGORIES:
        return category, ""
    for known in CATEGORIES:
        if category.startswith(known + "/"):
            return known, category[len(known) + 1:]
    return "99_نامشخص_و_بازبینی", ""


def sha256_file(path: Path, limit_bytes: int | None = None) -> str:
    h = hashlib.sha256()
    read = 0
    with open(path, "rb") as fh:
        while True:
            chunk_size = 1024 * 1024
            if limit_bytes is not None:
                remaining = limit_bytes - read
                if remaining <= 0:
                    break
                chunk_size = min(chunk_size, remaining)
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
            read += len(chunk)
    return h.hexdigest()


@dataclass
class FileRecord:
    path: str
    rel: str
    parent: str
    name: str
    ext: str
    size: int
    mtime: float
    kind: str = "file"
    depth: int = 0

    def to_dict(self) -> dict:
        return asdict(self)
