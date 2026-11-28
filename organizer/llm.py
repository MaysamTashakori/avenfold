from __future__ import annotations

import json
import re
from typing import Any

import requests

from .core import CATEGORIES, DEFAULT_MODEL


class OllamaError(RuntimeError):
    pass


def ollama_available(base_url: str = "http://127.0.0.1:11434", timeout: float = 2.0) -> bool:
    try:
        r = requests.get(base_url.rstrip("/") + "/api/tags", timeout=timeout)
        return r.ok
    except Exception:
        return False


def ensure_ollama(base_url: str = "http://127.0.0.1:11434", wait_seconds: float = 12.0) -> bool:
    """Start the local Ollama service when possible and wait for it."""
    if ollama_available(base_url):
        return True
    import subprocess
    import time

    kwargs = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if hasattr(subprocess, "DETACHED_PROCESS"):
        kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        subprocess.Popen(["ollama", "serve"], **kwargs)
    except Exception:
        return False
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if ollama_available(base_url, timeout=1.0):
            return True
        time.sleep(0.4)
    return False


def generate(prompt: str, model: str = DEFAULT_MODEL, base_url: str = "http://127.0.0.1:11434", timeout: int = 240) -> str:
    url = base_url.rstrip("/") + "/api/chat"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "format": "json",
        "keep_alive": "10m",
        "options": {"temperature": 0, "num_predict": 1800},
    }
    try:
        r = requests.post(url, json=payload, timeout=timeout)
    except Exception as exc:
        raise OllamaError(f"Cannot reach Ollama: {exc}") from exc
    if not r.ok:
        raise OllamaError(f"Ollama error {r.status_code}: {r.text[:300]}")
    data = r.json()
    return (data.get("message", {}).get("content") or data.get("response") or "").strip()


def extract_json_array(text: str) -> list[dict[str, Any]]:
    text = text.strip()
    try:
        value = json.loads(text)
        if isinstance(value, list):
            return [x for x in value if isinstance(x, dict)]
        if isinstance(value, dict):
            if "category" in value or "id" in value:
                return [value]
            for key in ("items", "results", "files", "classifications", "output", "data", "objects"):
                nested = value.get(key)
                if isinstance(nested, list):
                    return [x for x in nested if isinstance(x, dict)]
            for nested in value.values():
                if isinstance(nested, list):
                    return [x for x in nested if isinstance(x, dict)]
    except Exception:
        pass
    match = re.search(r"\[[\s\S]*\]", text)
    if not match:
        return []
    try:
        value = json.loads(match.group(0))
        if isinstance(value, list):
            return [x for x in value if isinstance(x, dict)]
    except Exception:
        return []
    return []


def classify_batch(
    items: list[dict[str, Any]],
    model: str = DEFAULT_MODEL,
    *,
    provider: str = "ollama",
    base_url: str = "",
    api_key: str = "",
) -> list[dict[str, Any]]:
    type_to_category = {
        "finance": "01_اسناد_مالی_و_حقوقی",
        "legal": "01_اسناد_مالی_و_حقوقی",
        "report": "02_گزارش‌ها_و_ارائه‌ها",
        "presentation": "02_گزارش‌ها_و_ارائه‌ها",
        "brand": "03_برند_و_هویت_بصری",
        "code": "04_پروژه‌ها_و_کد",
        "project": "04_پروژه‌ها_و_کد",
        "education": "05_آموزش_و_کتاب",
        "book": "05_آموزش_و_کتاب",
        "media": "06_رسانه_و_تصویر",
        "image": "06_رسانه_و_تصویر",
        "installer": "07_نرم‌افزار_و_نصب‌کننده",
        "software": "07_نرم‌افزار_و_نصب‌کننده",
        "archive": "08_فشرده‌سازی_و_نسخه‌پشتیبان",
        "backup": "08_فشرده‌سازی_و_نسخه‌پشتیبان",
        "personal": "09_شخصی_و_خانواده",
        "sensitive": "10_محرمانه_و_کلیدها",
        "unknown": "99_نامشخص_و_بازبینی",
    }
    compact = []
    for item in items:
        compact.append({
            "id": item["id"],
            "filename": item.get("name", ""),
            "parent_path": item.get("parent", ""),
            "extension": item.get("ext", ""),
            "content_excerpt": (item.get("excerpt") or "")[:180],
        })
    prompt = """Classify these files. Return only one valid JSON object with an "objects" array containing one object per input item.

Each object must use this shape:
{"id": number, "type": "finance|report|brand|code|education|media|installer|archive|personal|sensitive|unknown", "topic": "short entity or subject", "suggested_stem": "concise filename stem", "confidence": 0.0}

Rules:
- Copy id exactly from input.
- Type must be exactly one lowercase word from the list, not a combination.
- Filename and parent path are strong evidence. Excerpt is secondary.
- Topic should be the company, product, person or subject; keep Persian names in Persian when obvious.
- Do not choose unknown when the type is obvious from the filename or excerpt.
- If the filename is generic and the excerpt is empty, choose unknown with low confidence.

Input items:
""" + json.dumps(compact, ensure_ascii=False)
    if provider == "openai-compatible":
        if not base_url:
            raise OllamaError("Configure the API URL first")
        # Never send extracted content or parent paths to a remote provider.
        compact = [
            {"id": item["id"], "filename": item.get("name", ""), "extension": item.get("ext", "")}
            for item in items
        ]
        prompt = prompt.split("Input items:\n")[0] + "Input items:\n" + json.dumps(compact, ensure_ascii=False)
        try:
            response = requests.post(
                base_url.rstrip("/") + "/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
                json={"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0},
                timeout=90,
            )
            response.raise_for_status()
            raw = response.json()["choices"][0]["message"]["content"]
        except (requests.RequestException, KeyError, IndexError, ValueError) as exc:
            raise OllamaError(f"Model API request failed: {type(exc).__name__}") from exc
    else:
        raw = generate(prompt, model=model)
    parsed = extract_json_array(raw)
    normalized = []
    for obj in parsed:
        raw_type = str(obj.get("type") or "unknown").strip().lower()
        parts = [p.strip() for p in re.split(r"[/,;|\s]+", raw_type) if p.strip()]
        matched = next((p for p in parts if p in type_to_category), "unknown")
        obj["category"] = type_to_category[matched]
        obj["type"] = matched
        if not obj.get("reason"):
            obj["reason"] = "طبقه‌بندی مدل محلی بر اساس نام و متن"
        normalized.append(obj)
    if len(items) > 1:
        covered = {str(obj.get("id", "")) for obj in normalized}
        missing = [item for item in items if str(item.get("id", "")) not in covered]
        for item in missing:
            normalized.extend(classify_batch([item], model=model, provider=provider, base_url=base_url, api_key=api_key))
    return normalized
