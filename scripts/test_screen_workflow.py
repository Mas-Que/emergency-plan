"""回归林火流程、跨级权限、分支和触发条件。"""
import unittest
from pathlib import Path

from business_plan import compile_plan, read_json
from screen_workflow import preview
from source_review import extraction_digest
from test_business_plan import inputs


class ScreenTest(unittest.TestCase):
    def setUp(self):
        self.fire = read_json(Path(__file__).resolve().parents[1] / "assets/demo.json")

    def rows(self, level=1, **kwargs):
        result = preview(self.fire, level, **kwargs)
        self.assertTrue(result["preview_only"])
        return {row["id"]: row for row in result["items"]}

    def test_levels_and_permissions(self):
        for level in range(1, 5):
            rows = self.rows(level)
            self.assertEqual([key for key in rows if key.startswith("fire-sp")], [f"fire-sp{level}"])
            daily = rows["fire-sm4-8"]
            self.assertEqual(daily["stage"], "report")
            self.assertEqual(daily["timing"]["frequency"], "daily")
            self.assertEqual([x["base"] for x in daily["inheritance_path"]], list(range(level + 1, 5)))
            self.assertEqual(rows["fire-sa"]["stage"], "start")
            self.assertEqual(rows["fire-aftercare"]["stage"], "review")
            self.assertEqual(rows["fire-se-notify"]["depends_on"], ["fire-sw9"])
            self.assertTrue(all(not r["dispatch_allowed"] and r["topic"] not in ("workflow", "dispatch")
                                for r in rows.values()))
        self.assertIn("避免重复派出", self.rows(2)["fire-sm3-3"]["review"])
        self.assertNotIn("fire-sm3-3", self.rows(4))

    def test_missing_link_and_evidence(self):
        del self.fire["source"]["inheritance"]["2"]
        with self.assertRaisesRegex(ValueError, "基础等级"):
            self.rows()
        del self.fire["steps"][0]["source"]["evidence"]
        self.assertIn("evidence", preview(self.fire, 4)["pending"][0]["missing"])

    def test_conditional_and_recovery(self):
        self.assertEqual(self.rows()["fire-sr1"]["trigger_state"], "PENDING")
        self.assertEqual(self.rows(facts={"threat": True})["fire-sr1"]["trigger_state"], "MATCH")
        self.assertNotIn("fire-sr1", self.rows(facts={f["id"]: False for f in self.fire["fields"]}))
        self.assertNotIn("fire-info", self.rows(facts={"hq_info_active": False}))
        self.assertNotIn("fire-county", self.rows(phase="active_response"))
        self.assertNotIn("fire-sm4-8", self.rows(phase="recovery"))
        with self.assertRaises(ValueError):
            self.rows(facts={"threat": 1})

    def test_legacy_and_annotated_package(self):
        draft, config = inputs()
        self.assertEqual(len(preview(compile_plan(draft, config), 1)["pending"]), 2)
        draft["steps"][0].update(title="专项速报", stage="report", branch="专项",
                                 evidence=[dict(page=1, quote="样例条款")],
                                 trigger_expression=dict(field="metric", op="ge", value=5))
        config["extraction_sha256"] = extraction_digest(draft)
        package = compile_plan(draft, config)
        self.assertFalse(preview(package, 1)["items"])
        self.assertFalse(preview(package, 1, branches=["专项"], facts={"metric": 4.6})["items"])
        result = preview(package, 1, branches=["专项"], facts={"metric": 5})
        self.assertEqual(result["items"][0]["trigger_state"], "MATCH")
        self.assertEqual(result["items"][0]["sources"][0]["quote"], "样例条款")
        del package["steps"][0]["scope"]
        self.assertFalse(preview(package, 1, branches=["专项"])["items"])
