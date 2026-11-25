# Avenfold

**From clutter to clarity — a local-first, AI-assisted file organizer for Windows.**

Avenfold scans a messy folder, understands filenames and document content, proposes a topic-based structure, finds exact duplicates, and then — only after you review and approve every row — **moves** files into a clean folder tree. Every operation is logged and can be undone.

- **Local-first.** Everything runs on `127.0.0.1`. No telemetry. Files never leave your computer.
- **Human in the loop.** Scanning never moves anything. Sensitive, unknown or low-confidence items are never auto-approved.
- **Four languages.** فارسی، English، العربية، Français — with proper RTL/LTR layouts.
- **Optional cloud AI.** Works fully offline with Ollama. An OpenAI-compatible API can be connected explicitly; keys stay in memory only and cloud scans send filenames only, with per-scan consent.

## Quick start (portable exe)

1. Download `SmartFileOrganizer.exe` from Releases.
2. Run it — your browser opens the Avenfold workspace.
3. First launch: create your local account (password ≥ 12 characters).
4. Choose a folder, scan, review the plan, approve rows, then move.

## Build from source

```bat
pip install -r requirements.txt
cd frontend && npm install && npm run build && cd ..
python -m organizer web
```

Build the executable:

```bat
build_exe.bat
```

## CLI (advanced)

```bat
python -m organizer scan "C:\path\to\messy-folder" --output plans\scan-plan.json
python -m organizer execute plans\scan-plan.json "C:\path\to\messy-folder" --yes
python -m organizer undo path\to\manifest.jsonl
```

## Safety guarantees

- Dry-run scan; nothing moves during scanning.
- Move (not copy) by default; no overwrite — collisions get a unique suffix.
- SHA-256 exact duplicate detection; zero-byte files excluded; similar names are warnings only.
- Files matching sensitive patterns (keys, credentials, VPN…) are never opened or uploaded and stay in manual review.
- Full JSONL manifest per run; one-command undo.
- scrypt password hashing, CSRF protection, rate-limited login, loopback-only API.

## Architecture & security

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/SECURITY.md](docs/SECURITY.md).

## License

MIT — see [LICENSE](LICENSE).
