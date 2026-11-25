from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from organizer.web import STATE, update_rows


class WebSafetyTests(unittest.TestCase):
    def setUp(self):
        self.old_rows = STATE.rows
        self.old_plan_json = STATE.plan_json
        self.old_plan_csv = STATE.plan_csv
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        STATE.plan_json = root / "plan.json"
        STATE.plan_csv = root / "plan.csv"
        STATE.rows = [{
            "id": 1,
            "kind": "file",
            "action": "organize",
            "approved": True,
            "source": "invoice.txt",
            "target_dir": "01_اسناد_مالی_و_حقوقی",
            "target_name": "invoice.txt",
            "target_rel": "01_اسناد_مالی_و_حقوقی/invoice.txt",
            "category": "01_اسناد_مالی_و_حقوقی",
            "rule_category": "01_اسناد_مالی_و_حقوقی",
            "topic": "فاکتور",
            "confidence": 0.9,
            "reason": "test",
            "name": "invoice.txt",
            "parent": "",
            "ext": ".txt",
            "size": 10,
            "suggested_stem": "invoice",
            "extraction_status": "ok",
            "duplicate_of": "",
            "duplicate_group": "",
            "similar_to": "",
            "similarity": "",
            "sha256": "",
            "evidence": "invoice",
        }]

    def tearDown(self):
        STATE.rows = self.old_rows
        STATE.plan_json = self.old_plan_json
        STATE.plan_csv = self.old_plan_csv
        self.tmp.cleanup()

    def test_editing_row_into_unknown_auto_unapproves_it(self):
        result = update_rows({
            "rows": [{"id": 1, "approved": True, "category": "99_نامشخص_و_بازبینی", "topic": "x"}],
            "force": False,
        })
        self.assertEqual(result["changed"], 1)
        self.assertFalse(STATE.rows[0]["approved"])
        self.assertEqual(STATE.rows[0]["action"], "manual_review")
        self.assertEqual(result["rejected"][0]["reason"], "auto_unapproved_sensitive_or_unknown")

    def test_sensitive_approval_requires_explicit_force(self):
        STATE.rows[0]["category"] = "10_محرمانه_و_کلیدها"
        STATE.rows[0]["rule_category"] = "10_محرمانه_و_کلیدها"
        result = update_rows({
            "rows": [{"id": 1, "approved": True, "category": "10_محرمانه_و_کلیدها", "topic": "کلیدها"}],
            "force": False,
        })
        self.assertFalse(STATE.rows[0]["approved"])
        result = update_rows({
            "rows": [{"id": 1, "approved": True, "category": "10_محرمانه_و_کلیدها", "topic": "کلیدها"}],
            "force": True,
        })
        self.assertTrue(STATE.rows[0]["approved"])


if __name__ == "__main__":
    unittest.main()
