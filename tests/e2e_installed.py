"""End-to-end test against a running Avenfold server (installed or dev).

Usage:
    set AVENFOLD_TEST_PASSWORD=some-long-test-password   (optional; random default)
    python tests/e2e_installed.py [--port 8765]

Creates a temporary fixture folder, runs scan -> approve -> execute -> undo
through the real HTTP API, and verifies every file is restored. Nothing in the
fixture is user data; the folder is deleted at the end.
"""
from __future__ import annotations

import argparse
import secrets
import shutil
import sys
import tempfile
import time
from pathlib import Path

import requests


def find_server(preferred: int = 0) -> str:
    ports = [preferred] if preferred else list(range(8765, 8800))
    for port in ports:
        try:
            r = requests.get(f"http://127.0.0.1:{port}/api/auth/status", timeout=1.5)
            if r.status_code == 200 and r.headers.get("Server", "").startswith("Avenfold/"):
                return f"http://127.0.0.1:{port}"
        except requests.RequestException:
            continue
    raise SystemExit("No running Avenfold server found on ports 8765-8799")


def wait_job(session: requests.Session, base: str, headers: dict, job_id: str, timeout: float = 120) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = session.get(f"{base}/api/job?id={job_id}", timeout=5).json()["job"]
        if job["status"] != "running":
            return job
        time.sleep(0.6)
    raise SystemExit(f"Job {job_id} did not finish in time")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    base = find_server(args.port)
    print(f"server: {base}")

    session = requests.Session()
    password = secrets.token_urlsafe(16)
    username = "e2e-test-user"

    status = session.get(f"{base}/api/auth/status", timeout=5).json()
    if status["configured"] and not status["authenticated"]:
        print("FAIL: server already has an account; e2e must run on a fresh data dir")
        return 1
    r = session.post(f"{base}/api/auth/setup", json={"username": username, "password": password},
                     headers={"Origin": base}, timeout=5)
    assert r.status_code == 200, f"setup failed: {r.status_code} {r.text[:200]}"
    csrf = r.json()["csrf"]
    headers = {"X-CSRF-Token": csrf, "Origin": base}
    print("auth: setup ok")

    # --- fixture: reports, duplicates, a sensitive file, an installer ---
    fixture = Path(tempfile.mkdtemp(prefix="avenfold-e2e-"))
    try:
        (fixture / "report-q3-2026.txt").write_text("quarterly report revenue growth analysis " * 30, encoding="utf-8")
        (fixture / "photo-final.jpg").write_bytes(b"\xff\xd8\xff" + b"x" * 5000)
        (fixture / "photo-final-copy.jpg").write_bytes(b"\xff\xd8\xff" + b"x" * 5000)
        (fixture / "vpn-config.ovpn").write_text("client\nremote example.com\n", encoding="utf-8")
        (fixture / "setup-tool.exe").write_bytes(b"MZ" + b"y" * 3000)

        # --- scan (rules only: fast and deterministic) ---
        r = session.post(f"{base}/api/scan", json={"folder": str(fixture), "use_llm": False, "deep": False},
                         headers=headers, timeout=10)
        assert r.status_code == 200, f"scan start failed: {r.text[:200]}"
        job = wait_job(session, base, headers, r.json()["job"]["id"])
        assert job["status"] == "done", f"scan failed: {job.get('error')}"
        print("scan: done")

        plan = session.get(f"{base}/api/plan", timeout=5).json()
        rows = plan["rows"]
        assert len(rows) == 5, f"expected 5 rows, got {len(rows)}"
        by_name = {row["name"]: row for row in rows}
        pair = [by_name["photo-final.jpg"], by_name["photo-final-copy.jpg"]]
        assert any(row.get("duplicate_of") for row in pair), "exact duplicate not detected"
        assert not by_name["vpn-config.ovpn"]["approved"], "sensitive file must not be auto-approved"
        print(f"plan: {len(rows)} rows, duplicate + sensitive checks ok")

        # --- approve the two non-sensitive files and execute ---
        updates = []
        for name in ("report-q3-2026.txt", "photo-final.jpg", "photo-final-copy.jpg", "setup-tool.exe"):
            row = by_name[name]
            updates.append({"id": row["id"], "approved": True, "category": row["category"], "topic": row.get("topic", "")})
        r = session.post(f"{base}/api/plan/rows", json={"rows": updates}, headers=headers, timeout=10)
        assert r.status_code == 200, f"row update failed: {r.text[:200]}"

        r = session.post(f"{base}/api/execute", json={"confirm": True}, headers=headers, timeout=10)
        assert r.status_code == 200, f"execute start failed: {r.text[:200]}"
        job = wait_job(session, base, headers, r.json()["job"]["id"])
        assert job["status"] == "done", f"execute failed: {job.get('error')}"
        manifest = job["result"]["manifest"]
        moved_out = [p.name for p in fixture.iterdir() if p.name != "_organizer_logs"]
        assert not (fixture / "report-q3-2026.txt").exists(), "approved file still in source"
        assert (fixture / "vpn-config.ovpn").exists(), "sensitive file must stay in place"
        print(f"execute: moved, manifest={Path(manifest).name}")

        # --- undo ---
        r = session.post(f"{base}/api/undo", json={"confirm": True, "manifest": Path(manifest).name},
                         headers=headers, timeout=10)
        assert r.status_code == 200, f"undo start failed: {r.text[:200]}"
        job = wait_job(session, base, headers, r.json()["job"]["id"])
        assert job["status"] == "done", f"undo failed: {job.get('error')}"
        for name in ("report-q3-2026.txt", "photo-final.jpg", "photo-final-copy.jpg", "setup-tool.exe"):
            assert (fixture / name).exists(), f"{name} not restored"
        print("undo: all files restored")
    finally:
        shutil.rmtree(fixture, ignore_errors=True)

    print("E2E PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
