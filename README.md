<div align="center">

<img src="frontend/public/mark.svg" width="88" height="88" alt="Avenfold logo" />

# Avenfold

**From clutter to clarity.**

A local-first, AI-assisted file organizer for Windows —
it reads your messy folder, understands filenames and content,
finds exact duplicates, and moves everything into a clean topic structure.
**You approve every row before a single file moves.**

[فارسی](docs/README.fa.md) · [Download for Windows](https://github.com/MaysamTashakori/avenfold/releases/latest) · [Architecture](docs/ARCHITECTURE.md) · [Security](docs/SECURITY.md)

[![Release](https://img.shields.io/github/v/release/MaysamTashakori/avenfold?color=1b5b45)](https://github.com/MaysamTashakori/avenfold/releases)
[![CI](https://img.shields.io/github/actions/workflow/status/MaysamTashakori/avenfold/ci.yml?label=CI)](https://github.com/MaysamTashakori/avenfold/actions)
[![License: MIT](https://img.shields.io/badge/license-MIT-1b5b45)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-1b5b45)](https://github.com/MaysamTashakori/avenfold/releases)
[![Languages](https://img.shields.io/badge/ui-فارسی%20·%20EN%20·%20AR%20·%20FR-1b5b45)](#four-languages-one-workspace)

<img src="docs/screenshots/01-login-fa.png" width="820" alt="Avenfold secure sign-in" />

</div>

---

## Why Avenfold

Most organizer scripts move files first and ask questions never. Avenfold is built the other way around:

| | |
|---|---|
| 🔒 **Nothing moves until you say so** | Scanning is always a dry run. You review every file, edit its category and topic, and approve it — only then does anything move. |
| 🧠 **AI that advises, never decides** | Deterministic rules lead; the model only helps with ambiguous files, and only when independent evidence agrees. |
| 📁 **Moves, not copies** | Designed for full disks. Files relocate into topic folders inside the same drive — fast, no duplicates of your data. |
| 🔍 **Real duplicate detection** | Byte-identical files found by SHA-256. Similar names are warnings, never evidence. |
| 🛡 **Sensitive files stay untouched** | Keys, credentials, VPN configs — never opened, never uploaded, never auto-approved. |
| ↩️ **Full undo** | Every run writes a manifest. One click restores everything. |
| 🌐 **Offline by default** | Runs entirely on your machine with Ollama. Cloud AI is opt-in, filenames-only, per-scan consent. |

## Screenshots

<div align="center">
<img src="docs/screenshots/02-dashboard-fa.png" width="820" alt="Avenfold dashboard — Persian" />
</div>

<div align="center">
<table>
<tr>
<td><img src="docs/screenshots/03-files-fa.png" alt="File review — Persian" /></td>
<td><img src="docs/screenshots/05-dashboard-en.png" alt="Dashboard — English" /></td>
</tr>
<tr>
<td><img src="docs/screenshots/04-agents-fa.png" alt="Agents pipeline" /></td>
<td><img src="docs/screenshots/06-files-en.png" alt="File review — English" /></td>
</tr>
</table>
</div>

## Install (Windows 10/11)

1. Download **`Avenfold-Setup-0.3.0.exe`** from the [latest release](https://github.com/MaysamTashakori/avenfold/releases/latest).
2. Run it — installs per-user, no admin rights needed, adds desktop & start-menu shortcuts.
3. Launch **Avenfold**, create your local account, pick a folder, scan.
4. Review the plan, then press **Move approved files** when you're ready.

> Prefer portable? `Avenfold.exe` in the same release runs without installation.

## How it works

```
scan ──▶ extract evidence ──▶ detect duplicates ──▶ classify ──▶ you review ──▶ move & log
(dry run)   (filenames lead)     (SHA-256 exact)      (rules + AI)   (human gate)   (undoable)
```

- **Scanner** inventories names, sizes, types — never touches a byte of content it doesn't need.
- **Extractor** reads safe excerpts from PDF/DOCX/XLSX/PPTX/images; sensitive patterns skip extraction entirely.
- **Classifier** applies deterministic rules first. The LLM (local Qwen via Ollama, or your own OpenAI-compatible endpoint) only votes on ambiguous files — and its vote is rejected unless independent evidence agrees.
- **Reviewer** — that's you. Unknown, sensitive, and directory rows can't be auto-approved, ever.
- **Executor** moves approved files, never overwrites, writes a complete JSONL manifest, and supports full undo.

## Privacy, honestly

- Everything runs on `127.0.0.1`. No telemetry, no analytics, no accounts leave your machine.
- API keys live in memory only — never written to disk, plans, logs, or the frontend.
- Cloud classification sends **filenames and extensions only** — never file content, never folder paths — and only when you tick the consent box for that scan.
- Cloud endpoints must be HTTPS. Plain HTTP is accepted only for localhost.
- scrypt password hashing, CSRF on every mutation, rate-limited sign-in, strict CSP.

## Four languages, one workspace

فارسی · English · العربية · Français — with true RTL/LTR layout switching, Vazirmatn & DM Sans typography, and proper Persian microcopy.

## Build from source

```bat
pip install -r requirements.txt
cd frontend && npm install && npm run build && cd ..
python -m organizer web
```

Executable + installer:

```bat
build_exe.bat
```

Tests: `python -m unittest discover -s tests -v` — plus `tests/e2e_installed.py` for a full
scan → approve → move → undo cycle against a live instance.

## Roadmap

- [x] Local-first desktop app with reviewable plans
- [x] Windows installer & portable exe
- [x] Four-language React UI
- [x] Optional OpenAI-compatible provider with strict privacy bounds
- [ ] System-tray mode
- [ ] Watch folders & incremental re-scans
- [ ] Hosted team edition — metadata-only control plane, desktop connector does the moving ([design](docs/ARCHITECTURE.md))

## License

MIT — see [LICENSE](LICENSE).
