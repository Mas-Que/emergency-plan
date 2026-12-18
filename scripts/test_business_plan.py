"""Regression tests for business packages, evaluation, and SQLite persistence."""

import sqlite3
import unittest
from copy import deepcopy
from decimal import Decimal

from business_plan import compile_plan, evaluate, validate_package, workflow_preview
from plan_store import audit, load, save
from source_review import extraction_digest


def inputs():
    text = {"text": "样例条款", "cite": "第1页"}
    draft = {
        "plan": {
            "title": "测试预案", "doc_no": "样例〔1〕号", "source": "test.ofd",
            "source_status": "verified", "sha256": "a" * 64, "enabled": False, "issues": [],
            "expected_levels": ["一级", "二级"],
        },
        "levels": [
            {"name": name, "conditions": [{"text": f"{name}判据", "cite": "第1页"}],
             **{key: deepcopy(text) for key in ("start", "command", "dispatch", "termination")}}
            for name in ("一级", "二级")
        ],
        "groups": [{
            **text, "name": "现场组", "activation": "正式一级下设", "lead": "州级", "members": ["州级", "县级"],
        }],
        "steps": [
            {**text, "id": "first", "mode": "immediate", "trigger": "收到消息", "owner": "县级", "output": "首报"},
            {**text, "id": "second", "mode": "gate", "trigger": "正式启动", "owner": "州级", "output": "通知",
             "depends_on": ["first"]},
        ],
        "member_duties": [{**text, "unit": "州级"}],
    }
    config = {
        "version_id": "TEST-1", "hazard": "样例",
        "source_sha256": draft["plan"]["sha256"], "extraction_sha256": extraction_digest(draft),
        "fields": [
            {"id": "metric", "type": "number", "minimum": 0, "unit": "米"},
            {"id": "reported", "type": "boolean"},
        ],
        "levels": [
            {"level": 1, "match": "any", "criteria": [
                {"id": "high", "source_index": 1, "expression": {"field": "metric", "op": "ge", "value": 0.3}},
            ]},
            {"level": 2, "match": "any", "criteria": [
                {"id": "lower", "source_index": 1, "expression": {"all": [
                    {"field": "reported", "op": "eq", "value": True},
                    {"manual": "核实范围是否满足条款"},
                ]}},
            ]},
        ],
        "workflow": {
            "groups": [{"source_index": 1, "scope": [
                {"levels": [1], "phase": "active_response", "activation": "required", "note": "第1页"},
            ]}],
            "steps": [
                {"source_index": 1, "scope": [{"phase": "before_response", "note": "第1页"}]},
                {"source_index": 2, "scope": [{"levels": [1, 2], "phase": "active_response", "note": "第1页"}]},
            ],
        },
    }
    return draft, config


class BusinessPlanTest(unittest.TestCase):
    def setUp(self):
        self.draft, self.config = inputs()
        self.package = compile_plan(self.draft, self.config)

    def test_compiler_preserves_source_and_rejects_wrong_draft(self):
        self.assertEqual(self.package["levels"][1]["criteria"][0]["source"], self.draft["levels"][1]["conditions"][0])
        self.assertEqual(self.package["member_duties"][0]["source"], self.draft["member_duties"][0])
        self.draft["levels"][0]["conditions"][0]["text"] = "不同的草案判据"
        self.config["levels"][0]["criteria"][0]["source_index"] = 2
        with self.assertRaisesRegex(ValueError, "指纹"):
            compile_plan(self.draft, self.config)
        self.config["extraction_sha256"] = extraction_digest(self.draft)
        with self.assertRaisesRegex(ValueError, "逐条覆盖"):
            compile_plan(self.draft, self.config)

    def test_rejects_unknown_field_and_mistyped_event(self):
        expr = self.package["levels"][0]["criteria"][0]["expression"]
        expr["field"] = "not_registered"
        with self.assertRaisesRegex(ValueError, "未知字段"):
            validate_package(self.package)
        expr["field"] = "metric"
        with self.assertRaisesRegex(ValueError, "须为数字"):
            evaluate(self.package, {"metric": "0.3"})
        with self.assertRaisesRegex(ValueError, "超出"):
            evaluate(self.package, {"metric": -1})

    def test_decimal_boundary_and_missing_values(self):
        at = evaluate(self.package, {"metric": Decimal("0.3"), "reported": False})
        below = evaluate(self.package, {"metric": Decimal("0.2999999999999999999"), "reported": False})
        missing = evaluate(self.package, {"metric": None, "reported": False})
        self.assertEqual((at["suggested_level"], below["status"], missing["pending_levels"]), (1, "NO_MATCH", [1]))
        self.assertEqual(missing["levels"][0]["missing_fields"], ["metric"])
        self.assertIs(at["formal_action"], False)

    def test_manual_review_never_bypasses_quantified_gate(self):
        facts = {"metric": 0, "reported": True}
        pending = evaluate(self.package, facts, event_id="case1")
        key = pending["levels"][1]["pending_reviews"][0]["key"]
        decision = {"matched": True, "reviewer": "测试岗", "basis": "测试核对单"}
        review = {"context": pending["review_context"], "decisions": {key: decision}}
        self.assertEqual(evaluate(self.package, facts, review, event_id="case1")["suggested_level"], 2)
        with self.assertRaisesRegex(ValueError, "现场事实快照"):
            evaluate(self.package, {**facts, "reported": False}, review, event_id="case1")
        self.assertEqual(evaluate(self.package, {**facts, "metric": Decimal("0.00")}, review,
                                  event_id="case1")["suggested_level"], 2)
        with self.assertRaisesRegex(ValueError, "未登记"):
            evaluate(self.package, facts, {**review, "decisions": {"unknown": decision}}, event_id="case1")
        with self.assertRaisesRegex(ValueError, "须提供"):
            evaluate(self.package, facts, {**review, "decisions": {key: {"matched": False}}}, event_id="case1")
        with self.assertRaisesRegex(ValueError, "同一事件"):
            evaluate(self.package, facts, review, event_id="case2")
        self.package["revision"] = 2
        with self.assertRaisesRegex(ValueError, "修订内容"):
            evaluate(self.package, facts, review, event_id="case1")

    def test_multiple_matches_and_rule_conflict(self):
        facts = {"metric": 0.3, "reported": True}
        pending = evaluate(self.package, facts, event_id="case1")
        self.assertEqual((pending["matched_levels"], pending["pending_levels"]), ([1], [2]))
        key = pending["levels"][1]["pending_reviews"][0]["key"]
        reviews = {"context": pending["review_context"],
                   "decisions": {key: {"matched": True, "reviewer": "测试岗", "basis": "测试核对单"}}}
        result = evaluate(self.package, facts, reviews, event_id="case1")
        self.assertEqual(result["matched_levels"], [1, 2])
        self.assertIsNone(result["suggested_level"])
        self.package["levels"][0]["criteria"][0]["source"]["status"] = "待核"
        with self.assertRaisesRegex(ValueError, "须保留人工判断"):
            validate_package(self.package)

    def test_workflow_respects_phase_level_and_predecessors(self):
        first = workflow_preview(self.package, phase="before_response")
        self.assertEqual([row["id"] for row in first["steps"]], ["first"])
        self.assertFalse(first["groups"])
        active = workflow_preview(self.package, 1, "active_response")
        self.assertEqual(active["steps"][0]["state"], "WAITING_FOR_PREDECESSORS")
        self.assertEqual(active["groups"][0]["scope"][0]["activation"], "required")
        ready = workflow_preview(self.package, 1, "active_response", ["first"])
        self.assertEqual(ready["steps"][0]["state"], "IN_SCOPE")
        self.assertFalse(ready["trigger_evaluated"])
        self.assertFalse(workflow_preview(self.package, 2, "active_response")["groups"])
        with self.assertRaisesRegex(ValueError, "未完成的前置步骤"):
            workflow_preview(self.package, 1, "active_response", ["second"])
        self.package["steps"][1]["scope"][0].pop("phase")
        unknown = workflow_preview(self.package, 1, "active_response")
        self.assertEqual(unknown["steps"][0]["state"], "SCOPE_UNCONFIRMED")

    def test_dangling_scope_or_dependency_is_rejected(self):
        self.config["workflow"]["steps"][0]["scope"][0]["levels"] = [3]
        with self.assertRaisesRegex(ValueError, "未声明等级"):
            compile_plan(self.draft, self.config)
        self.package["steps"][0]["source"]["depends_on"] = ["second"]
        with self.assertRaisesRegex(ValueError, "循环"):
            validate_package(self.package)

    def test_event_scope_blocks_outside_or_unknown_facts(self):
        self.config["event_scope"] = {
            "expression": {"field": "reported", "op": "eq", "value": True},
            "cite": "第2页", "out_of_scope_note": "范围外", "pending_note": "请核实范围",
        }
        package = compile_plan(self.draft, self.config)
        for value, expected in ((False, "OUT_OF_SCOPE"), (None, "SCOPE_REVIEW")):
            result = evaluate(package, {"metric": 1, "reported": value})
            self.assertEqual(result["status"], expected)
            self.assertEqual(result["matched_levels"], [])
        self.assertEqual(evaluate(package, {"metric": 1, "reported": True})["matched_levels"], [1])

    def test_pending_rule_cannot_hide_manual_in_optional_branch(self):
        rule = self.package["levels"][0]["criteria"][0]
        rule["source"]["status"] = "待核"
        rule["expression"] = {"any": [rule["expression"], {"manual": "端点有出入"}]}
        with self.assertRaisesRegex(ValueError, "须登记已核清"):
            validate_package(self.package)
        rule["verified_partial"] = {"text": "核对说明", "cite": "第1页"}
        validate_package(self.package)

    def test_sqlite_roundtrip_idempotent_and_versioned(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        self.assertEqual(save(db, self.package), "saved")
        self.assertEqual(save(db, self.package), "unchanged")
        self.assertEqual(load(db, "TEST-1"), self.package)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM skill_plan_response_criteria").fetchone(), (2,))
        self.assertEqual(db.execute("SELECT COUNT(*) FROM skill_plan_response_details").fetchone(), (8,))
        self.assertEqual(db.execute("SELECT COUNT(*) FROM skill_plan_member_duties").fetchone(), (1,))
        edited = deepcopy(self.package)
        edited["levels"][0]["criteria"][0]["expression"]["value"] = 0.5
        with self.assertRaisesRegex(ValueError, "已保存不同内容"):
            save(db, edited)
        edited["revision"] = 2
        self.assertEqual(save(db, edited), "saved")
        self.assertEqual(load(db, "TEST-1", 1), self.package)
        self.assertEqual(load(db, "TEST-1"), edited)
        edited["revision"] = 3
        edited["source"]["sha256"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "其他灾种或原件"):
            save(db, edited)

    def test_sqlite_audit_detects_mirrored_row_and_view_drift(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        save(db, self.package)
        self.assertEqual(audit(db)["status"], "PASS")
        db.execute("DELETE FROM skill_plan_record WHERE record_id = 'high'")
        db.execute("DROP VIEW skill_plan_steps")
        db.execute("CREATE VIEW skill_plan_steps AS SELECT * FROM skill_plan_record WHERE 0")
        result = audit(db)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("条目表" in item for item in result["findings"]))
        self.assertTrue(any("skill_plan_steps" in item for item in result["findings"]))
        with self.assertRaisesRegex(ValueError, "条目表"):
            save(db, self.package)
        db.execute("UPDATE skill_plan_version SET hazard = '其他灾害'")
        with self.assertRaisesRegex(ValueError, "版本列与业务包不一致"):
            load(db, self.package["version_id"])

    def test_sqlite_audit_detects_view_rows_for_unknown_versions(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        save(db, self.package)
        db.execute("DROP VIEW skill_plan_steps")
        db.execute("""CREATE VIEW skill_plan_steps AS
            SELECT version_id, revision, category, NULLIF(response_level, 0) AS response_level,
                   record_id, sort_no, record_json FROM skill_plan_record WHERE category = 'step'
            UNION ALL SELECT 'unknown', 1, 'step', NULL, 'first', 1, '{}'
        """)
        self.assertTrue(any("含未登记版本" in item for item in audit(db)["findings"]))

    def test_sqlite_rejects_revision_omitting_a_record_from_same_extraction(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        save(db, self.package)
        revised = deepcopy(self.package)
        revised["revision"] = 2
        revised["groups"] = []
        with self.assertRaisesRegex(ValueError, "相同拆解指纹"):
            save(db, revised)

    def test_sqlite_write_failure_rolls_back_version(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        save(db, self.package)
        db.execute("""CREATE TRIGGER reject_step BEFORE INSERT ON skill_plan_record
                       WHEN NEW.category='step' BEGIN SELECT RAISE(ABORT, 'simulated failure'); END""")
        self.package["revision"] = 2
        with self.assertRaises(sqlite3.IntegrityError):
            save(db, self.package)
        self.assertEqual(db.execute("SELECT revision FROM skill_plan_versions").fetchall(), [(1,)])
        self.assertFalse(db.in_transaction)

    def test_sqlite_cannot_save_self_enabled_package(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        self.package["source"]["enabled"] = True
        with self.assertRaisesRegex(ValueError, "未启用状态"):
            save(db, self.package)
        self.assertFalse(db.execute("SELECT name FROM sqlite_master").fetchall())


if __name__ == "__main__":
    unittest.main()
