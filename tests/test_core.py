from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from organizer.core import is_sensitive_name, sanitize_component
from organizer.executor import execute_plan, undo_manifest
from organizer.llm import extract_json_array
from organizer.planner import build_plan, write_plan
from organizer.scanner import scan_folder


class CoreTests(unittest.TestCase):
    def test_sanitize_component_removes_invalid_chars(self):
        self.assertEqual(sanitize_component(r'a/b\c:d*e?f"g<h>i|j'), "a-b-c-d-e-f-g-h-i-j")

    def test_sensitive_names(self):
        self.assertTrue(is_sensitive_name("client_secret_123.json"))
        self.assertTrue(is_sensitive_name("github-recovery-codes.txt"))
        self.assertTrue(is_sensitive_name("vpn.ovpn"))
        self.assertFalse(is_sensitive_name("invoice_1405.pdf"))

    def test_extract_json_array_accepts_single_object_and_nested_items(self):
        one = extract_json_array('{"id": 1, "category": "x"}')
        self.assertEqual(len(one), 1)
        nested = extract_json_array('{"items": [{"id": 2, "category": "x"}]}')
        self.assertEqual(nested[0]["id"], 2)

    def test_plan_detects_exact_duplicate_and_sensitive_file(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a.txt").write_text("same", encoding="utf-8")
            (root / "b.txt").write_text("same", encoding="utf-8")
            (root / "client_secret_test.json").write_text("{}", encoding="utf-8")
            records = scan_folder(root)
            rows = build_plan(records, root=root, use_llm=False, log=lambda *_: None)
            by_name = {r["name"]: r for r in rows}
            self.assertEqual(by_name["b.txt"]["category"], "00_تکراری‌ها")
            self.assertEqual(by_name["client_secret_test.json"]["action"], "manual_review")
            self.assertEqual(by_name["client_secret_test.json"]["extraction_status"], "sensitive")

    def test_execute_move_and_undo(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "invoice_test.txt").write_text("invoice فاکتور", encoding="utf-8")
            records = scan_folder(root)
            rows = build_plan(records, root=root, use_llm=False, threshold=0.6, log=lambda *_: None)
            self.assertEqual(len(rows), 1)
            self.assertTrue(rows[0]["approved"])
            plan_path, _ = write_plan(rows, root / "plan.json")
            logs = []
            manifest = execute_plan(plan_path, root, mode="move", yes=True, log=logs.append)
            self.assertFalse((root / "invoice_test.txt").exists())
            undo_manifest(manifest, log=logs.append)
            self.assertTrue((root / "invoice_test.txt").exists())

    def test_execute_honors_reviewed_csv(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "invoice_test.txt").write_text("invoice فاکتور", encoding="utf-8")
            records = scan_folder(root)
            rows = build_plan(records, root=root, use_llm=False, threshold=0.6, log=lambda *_: None)
            plan_path, csv_path = write_plan(rows, root / "plan.json")
            csv_text = csv_path.read_text(encoding="utf-8-sig")
            csv_path.write_text(csv_text.replace("True", "False"), encoding="utf-8-sig")
            try:
                execute_plan(plan_path, root, mode="move", yes=True, log=lambda *_: None)
            except Exception as exc:
                self.assertIn("No approved", str(exc))
            else:
                self.fail("execution should stop when the reviewed CSV unapproves rows")
            self.assertTrue((root / "invoice_test.txt").exists())

    def test_secret_content_is_not_stored_in_plan(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "notes.txt").write_text("normal title" + chr(10) + "password: super-secret-value", encoding="utf-8")
            rows = build_plan(scan_folder(root), root=root, use_llm=False, log=lambda *_: None)
            row = rows[0]
            self.assertEqual(row["category"], "10_محرمانه_و_کلیدها")
            self.assertEqual(row["extraction_status"], "sensitive_content")
            self.assertNotIn("super-secret", row.get("evidence", ""))


if __name__ == "__main__":
    unittest.main()
