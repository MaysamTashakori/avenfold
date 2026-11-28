from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path


def data_dir() -> Path:
    override = os.environ.get("AVENFOLD_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    root = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share"))
    return root / "Avenfold"


class LocalSecurity:
    def __init__(self, root: Path | None = None):
        self.root = root or data_dir()
        self.path = self.root / "settings.json"
        self.lock = threading.RLock()
        self.sessions: dict[str, tuple[float, str]] = {}
        self.failures: dict[str, tuple[int, float]] = {}
        self.settings = self._load()
        # The key is stored only in the local user-data settings file (never in the
        # project directory, never synced anywhere) so the cloud provider survives
        # restarts; the user explicitly opts in by saving cloud settings.
        self.api_key = str(self.settings.get("api_key", "") or "")

    def _load(self) -> dict:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, self.path)
        if os.name == "posix":
            os.chmod(self.path, 0o600)

    @property
    def configured(self) -> bool:
        return bool(self.settings.get("password_hash"))

    @staticmethod
    def _hash(password: str, salt: bytes) -> str:
        return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1).hex()

    def setup(self, username: str, password: str) -> tuple[str, str]:
        with self.lock:
            if self.configured:
                raise ValueError("Account already configured")
            username = username.strip()
            if not 2 <= len(username) <= 64 or len(password) < 12:
                raise ValueError("Username must be 2-64 characters and password at least 12 characters")
            salt = secrets.token_bytes(16)
            self.settings.update({
                "username": username,
                "password_salt": salt.hex(),
                "password_hash": self._hash(password, salt),
            })
            self._save()
            return self._session()

    def login(self, username: str, password: str, remote: str = "local") -> tuple[str, str]:
        with self.lock:
            count, last = self.failures.get(remote, (0, 0))
            if count >= 5 and time.time() - last < 60:
                raise ValueError("Too many attempts; try again in one minute")
            salt = bytes.fromhex(self.settings.get("password_salt", "")) if self.configured else secrets.token_bytes(16)
            expected = self.settings.get("password_hash", "")
            valid = hmac.compare_digest(self._hash(password, salt), expected)
            valid = valid and hmac.compare_digest(username, self.settings.get("username", ""))
            if not valid:
                self.failures[remote] = (count + 1 if time.time() - last < 60 else 1, time.time())
                raise ValueError("Invalid credentials")
            self.failures.pop(remote, None)
            return self._session()

    def _session(self) -> tuple[str, str]:
        session = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(32)
        self.sessions[session] = (time.time() + 8 * 3600, csrf)
        return session, csrf

    def csrf_for(self, session: str) -> str | None:
        with self.lock:
            value = self.sessions.get(session)
            if not value:
                return None
            if value[0] < time.time():
                self.sessions.pop(session, None)
                return None
            return value[1]

    def logout(self, session: str) -> None:
        with self.lock:
            self.sessions.pop(session, None)

    def public_settings(self) -> dict:
        return {
            "username": self.settings.get("username", ""),
            "folder": self.settings.get("folder", ""),
            "provider": self.settings.get("provider", "ollama"),
            "base_url": self.settings.get("base_url", ""),
            "model": self.settings.get("model", "qwen2.5:3b"),
            "api_key_set": bool(self.api_key),
        }

    def update_settings(self, payload: dict) -> dict:
        provider = str(payload.get("provider", "ollama"))
        if provider not in {"ollama", "openai-compatible"}:
            raise ValueError("Unsupported provider")
        base_url = str(payload.get("base_url", "")).strip().rstrip("/")
        if provider == "openai-compatible":
            from urllib.parse import urlparse
            parsed = urlparse(base_url)
            if parsed.scheme != "https" and not (
                parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"}
            ):
                raise ValueError("Cloud APIs require HTTPS; HTTP is allowed only on localhost")
            if parsed.username or parsed.password or not parsed.hostname:
                raise ValueError("Invalid API URL")
        with self.lock:
            key = payload.get("api_key")
            if key is not None:
                self.api_key = str(key).strip()
                self.settings["api_key"] = self.api_key
            self.settings.update({
                "provider": provider,
                "base_url": base_url,
                "model": str(payload.get("model", "qwen2.5:3b"))[:120],
                "folder": str(payload.get("folder", ""))[:1000],
            })
            self._save()
        return self.public_settings()
