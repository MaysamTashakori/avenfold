from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .core import DEFAULT_MODEL
from .executor import execute_plan, undo_manifest
from .llm import ensure_ollama, ollama_available
from .planner import build_plan, summarize_plan, write_plan
from .scanner import scan_folder

DEFAULT_MESSY_FOLDER = ""  # set your own folder in the UI or CLI


class OrganizerApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Smart File Organizer - Local AI")
        self.geometry("980x680")
        self.minsize(820, 560)
        self.plan_json: Path | None = None
        self.plan_csv: Path | None = None
        self.last_manifest: Path | None = None
        self.busy = False
        self.rows: list[dict] = []
        self.row_by_iid: dict[str, dict] = {}

        self.folder_var = tk.StringVar(value=DEFAULT_MESSY_FOLDER if Path(DEFAULT_MESSY_FOLDER).exists() else str(Path.home()))
        self.model_var = tk.StringVar(value=DEFAULT_MODEL)
        self.threshold_var = tk.StringVar(value="0.65")
        self.use_llm_var = tk.BooleanVar(value=True)
        self.deep_var = tk.BooleanVar(value=False)
        self.rename_var = tk.BooleanVar(value=False)

        self._build()
        self.log("Ready. Scan only creates a plan; it does not move files.")
        if ollama_available():
            self.log("Ollama is available.")
        else:
            self.log("Ollama is not reachable. Rule-based fallback will be used.")

    def _build(self):
        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")
        ttk.Label(top, text="Folder").grid(row=0, column=0, sticky="w")
        ttk.Entry(top, textvariable=self.folder_var).grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Button(top, text="Browse", command=self.browse).grid(row=0, column=2)
        ttk.Label(top, text="Ollama model").grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(top, textvariable=self.model_var, width=30).grid(row=1, column=1, sticky="w", padx=6, pady=(8, 0))
        ttk.Label(top, text="Confidence").grid(row=1, column=2, sticky="e", pady=(8, 0))
        ttk.Entry(top, textvariable=self.threshold_var, width=8).grid(row=1, column=3, sticky="w", padx=4, pady=(8, 0))
        top.columnconfigure(1, weight=1)

        opts = ttk.Frame(self, padding=(10, 0, 10, 8))
        opts.pack(fill="x")
        ttk.Checkbutton(opts, text="Use local AI", variable=self.use_llm_var).pack(side="left", padx=(0, 16))
        ttk.Checkbutton(opts, text="Deep scan (risky)", variable=self.deep_var).pack(side="left", padx=(0, 16))
        ttk.Checkbutton(opts, text="Rename files (not recommended)", variable=self.rename_var).pack(side="left")

        buttons = ttk.Frame(self, padding=(10, 0, 10, 8))
        buttons.pack(fill="x")
        self.scan_btn = ttk.Button(buttons, text="1. Scan / Build plan", command=self.scan_async)
        self.scan_btn.pack(side="left", padx=(0, 8))
        self.open_btn = ttk.Button(buttons, text="Open CSV plan", command=self.open_csv, state="disabled")
        self.open_btn.pack(side="left", padx=(0, 8))
        self.exec_btn = ttk.Button(buttons, text="2. Execute approved rows (MOVE)", command=self.execute_async)
        self.exec_btn.pack(side="left", padx=(0, 8))
        self.undo_btn = ttk.Button(buttons, text="Undo manifest", command=self.undo_async)
        self.undo_btn.pack(side="left")

        review_buttons = ttk.Frame(self, padding=(10, 0, 10, 6))
        review_buttons.pack(fill="x")
        ttk.Button(review_buttons, text="Approve selected", command=lambda: self.set_selected_approved(True)).pack(side="left", padx=(0, 8))
        ttk.Button(review_buttons, text="Unapprove selected", command=lambda: self.set_selected_approved(False)).pack(side="left")
        ttk.Label(review_buttons, text="Double-click a row to toggle approval").pack(side="left", padx=16)

        self.summary = ttk.Label(self, text="", padding=(10, 0, 10, 6), justify="left")
        self.summary.pack(fill="x")

        tree_frame = ttk.Frame(self, padding=(10, 0, 10, 6))
        tree_frame.pack(fill="both", expand=True)
        columns = ("approved", "action", "category", "topic", "confidence", "source", "target")
        self.tree = ttk.Treeview(tree_frame, columns=columns, show="headings", height=13)
        headings = {
            "approved": "Approved", "action": "Action", "category": "Category", "topic": "Topic",
            "confidence": "Conf.", "source": "Source", "target": "Target",
        }
        widths = {"approved": 70, "action": 95, "category": 150, "topic": 130, "confidence": 55, "source": 220, "target": 260}
        for col in columns:
            self.tree.heading(col, text=headings[col])
            self.tree.column(col, width=widths[col], anchor="w", stretch=col in {"source", "target", "topic"})
        yscroll = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=yscroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        yscroll.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", self.toggle_selected)

        self.text = tk.Text(self, wrap="word", font=("Consolas", 10), height=9)
        self.text.pack(fill="x", padx=10, pady=(0, 10))
        self.text.configure(state="disabled")

    def populate_tree(self, rows: list[dict]):
        self.rows = rows
        self.row_by_iid = {}
        for item in self.tree.get_children():
            self.tree.delete(item)
        for idx, row in enumerate(rows):
            iid = str(idx)
            self.row_by_iid[iid] = row
            values = (
                "yes" if row.get("approved") else "no",
                row.get("action", ""),
                row.get("category", ""),
                row.get("topic", ""),
                row.get("confidence", ""),
                row.get("source", ""),
                row.get("target_rel", ""),
            )
            self.tree.insert("", "end", iid=iid, values=values)

    def sync_plan_files(self):
        if not self.plan_json or not self.rows:
            return
        try:
            write_plan(self.rows, self.plan_json, self.plan_csv)
        except Exception as exc:
            self.log(f"PLAN SYNC WARNING: {exc}")

    def set_selected_approved(self, approved: bool):
        selected = self.tree.selection()
        if not selected:
            return
        for iid in selected:
            row = self.row_by_iid.get(iid)
            if not row:
                continue
            row["approved"] = approved
            row["action"] = "organize" if approved else "manual_review"
            self.tree.set(iid, "approved", "yes" if approved else "no")
            self.tree.set(iid, "action", row["action"])
        self.sync_plan_files()
        self.log(f"Updated {len(selected)} selected rows in the review plan.")

    def toggle_selected(self, _event=None):
        selected = self.tree.selection()
        if not selected:
            return
        row = self.row_by_iid.get(selected[0])
        if row:
            self.set_selected_approved(not bool(row.get("approved")))

    def log(self, message: str):
        def append():
            self.text.configure(state="normal")
            self.text.insert("end", str(message) + "\n")
            self.text.see("end")
            self.text.configure(state="disabled")
        self.after(0, append)

    def set_busy(self, value: bool):
        self.busy = value
        state = "disabled" if value else "normal"
        for widget in (self.scan_btn, self.exec_btn, self.undo_btn):
            widget.configure(state=state)
        if value:
            self.open_btn.configure(state="disabled")
        elif self.plan_csv:
            self.open_btn.configure(state="normal")

    def browse(self):
        folder = filedialog.askdirectory(initialdir=self.folder_var.get())
        if folder:
            self.folder_var.set(folder)

    def scan_async(self):
        if self.busy:
            return
        folder = self.folder_var.get().strip()
        if not Path(folder).is_dir():
            messagebox.showerror("Folder not found", folder)
            return
        if self.deep_var.get():
            ok = messagebox.askyesno(
                "Deep scan",
                "Deep scan reads inside existing folders and may expose project internals. Continue?",
            )
            if not ok:
                return
        self.set_busy(True)
        threading.Thread(target=self._scan_worker, args=(folder,), daemon=True).start()

    def _scan_worker(self, folder: str):
        try:
            self.log("Scanning and extracting evidence...")
            root = Path(folder).resolve()
            records = scan_folder(root, recursive=self.deep_var.get())
            self.log(f"Records found: {len(records)}")
            use_llm = self.use_llm_var.get() and ensure_ollama()
            if self.use_llm_var.get() and not use_llm:
                self.log("Ollama unavailable; using rule-based classification.")
            try:
                threshold = float(self.threshold_var.get())
            except ValueError:
                threshold = 0.65
            rows = build_plan(
                records,
                root=root,
                use_llm=use_llm,
                model=self.model_var.get().strip() or DEFAULT_MODEL,
                threshold=threshold,
                log=self.log,
            )
            plans_dir = Path(__file__).resolve().parent.parent / "plans"
            plans_dir.mkdir(exist_ok=True)
            out = plans_dir / f"organize-plan-{time.strftime('%Y%m%d-%H%M%S')}.json"
            self.plan_json, self.plan_csv = write_plan(rows, out)
            summary = summarize_plan(rows)
            self.after(0, lambda: self.summary.configure(text=(
                f"items={summary['items']}  approved={summary['approved']}  needs_review={summary.get('needs_review', 0)}  "
                f"duplicates={summary['duplicates']}  manual_review={summary['manual_review']}"
            )))
            self.after(0, lambda rows_copy=rows: self.populate_tree(rows_copy))
            self.log(f"Plan JSON: {self.plan_json}")
            self.log(f"Plan CSV: {self.plan_csv}")
            self.log("Nothing has been moved. Review the CSV before executing.")
        except Exception as exc:
            self.log(f"SCAN ERROR: {exc}")
        finally:
            self.after(0, lambda: self.set_busy(False))

    def open_csv(self):
        if self.plan_csv and self.plan_csv.exists():
            os.startfile(self.plan_csv)  # type: ignore[attr-defined]

    def execute_async(self):
        if self.busy:
            return
        if not self.plan_json or not self.plan_json.exists():
            messagebox.showwarning("No plan", "First create a scan plan.")
            return
        msg = (
            "Approved files will be MOVED, not copied. Exact duplicates go to 00_تکراری‌ها.\n"
            "Low-confidence, sensitive files and folders stay for manual review.\n\n"
            "Have you reviewed the CSV plan?"
        )
        if not messagebox.askyesno("Confirm MOVE", msg):
            return
        self.set_busy(True)
        threading.Thread(target=self._execute_worker, daemon=True).start()

    def _execute_worker(self):
        try:
            manifest = execute_plan(
                self.plan_json,
                source_root=self.folder_var.get().strip(),
                output_root=self.folder_var.get().strip(),
                mode="move",
                rename=self.rename_var.get(),
                yes=True,
                log=self.log,
            )
            self.last_manifest = manifest
        except Exception as exc:
            self.log(f"EXECUTE ERROR: {exc}")
        finally:
            self.after(0, lambda: self.set_busy(False))

    def undo_async(self):
        if self.busy:
            return
        initial = str(self.last_manifest) if self.last_manifest else str(Path(self.folder_var.get()) / "_organizer_logs")
        initialdir = initial if Path(initial).is_dir() else str(Path(initial).parent) if Path(initial).parent.is_dir() else None
        path = filedialog.askopenfilename(
            title="Choose manifest jsonl",
            initialdir=initialdir,
            filetypes=[("Manifest", "*.jsonl"), ("All files", "*.*")],
        )
        if not path:
            return
        if not messagebox.askyesno("Confirm undo", "Undo operations recorded in this manifest?"):
            return
        self.set_busy(True)
        threading.Thread(target=self._undo_worker, args=(path,), daemon=True).start()

    def _undo_worker(self, path: str):
        try:
            undo_manifest(path, log=self.log)
        except Exception as exc:
            self.log(f"UNDO ERROR: {exc}")
        finally:
            self.after(0, lambda: self.set_busy(False))


def main():
    app = OrganizerApp()
    app.mainloop()


if __name__ == "__main__":
    main()
