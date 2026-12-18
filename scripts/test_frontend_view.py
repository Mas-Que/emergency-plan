"""End-to-end projections using a local Word fixture with real paragraph coordinates."""
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from business_plan import compile_plan, evaluate
from check_plan import details, iter_records
from frontend_view import build
from screen_workflow import preview
from source_review import check_source, extraction_digest
from test_business_plan import inputs


class ProjectionTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name, "测试预案.docx")
        self.package = self.file.with_suffix(".json")
        self.draft, self.config = inputs()
        with ZipFile(self.file, "w") as z:
            z.writestr("word/document.xml", """
              <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
              <w:body><w:p><w:r><w:t>测试应急预案</w:t></w:r></w:p>
              <w:p><w:r><w:t>办公室每日核实情况。</w:t></w:r></w:p></w:body></w:document>""")
        self.config["source_sha256"] = sha256(self.file.read_bytes()).hexdigest()
        self.draft["plan"].update(source=self.file.name, sha256=self.config["source_sha256"])
        for record in iter_records(self.draft):
            record.update(cite="第2段", evidence=[dict(paragraph=2, quote="办公室每日核实情况")])
        for step in self.draft["steps"]:
            step.update(stage="report", title="核实情况")
        self.config["workflow"]["member_duties"] = [
            dict(source_index=1, scope=[dict(phase="any_time", note="第2段")])]

    def compile(self):
        self.config["extraction_sha256"] = extraction_digest(self.draft)
        data = compile_plan(self.draft, self.config)
        self.package.write_text(json.dumps(data), encoding="utf-8")
        return data

    def test_automatic_and_verified_output_are_distinct(self):
        self.assertNotIn("planView", build(self.file))
        with self.assertRaisesRegex(ValueError, "业务包"):
            build(self.file, strict=True)
        self.draft["steps"][0]["trigger_expression"] = dict(field="reported", op="eq", value=True)
        self.compile()
        result = build(self.file, self.package, strict=True)
        self.assertEqual(result["fieldAudit"]["missing"], {})
        self.assertNotIn("skillPackage", result)
        self.assertTrue(result["workflowNodes"][0]["requiresTrigger"])
        self.assertNotIn("triggerExpression", result["workflowNodes"][0])
        self.assertTrue(all(not row["dispatchAllowed"] for row in result["workflowNodes"]))
        self.assertIn("业务人员", result["planView"]["levels"][1]["criteria"][0]["review"])
        self.assertIn("第2段", details(self.draft["steps"][0]))

    def test_wrong_word_position_and_missing_stage(self):
        first = self.draft["steps"][0]
        del first["stage"]
        self.compile()
        with self.assertRaisesRegex(ValueError, "补齐"):
            build(self.file, self.package, strict=True)
        self.assertEqual(build(self.file, self.package)["fieldAudit"]["missing"]["stage"], ["first"])
        first["evidence"][0]["paragraph"] = 1
        self.compile()
        self.assertTrue(check_source(self.draft, self.file, require_evidence=True))
        with self.assertRaisesRegex(ValueError, "段落"):
            build(self.file, self.package)

    def test_child_word_page_remains_review_only(self):
        self.draft["groups"][0]["unit_duties"] = [
            dict(unit="县级", text="核实情况", cite="原文", evidence=[dict(page=10, quote="办公室每日")])]
        self.compile()
        self.assertTrue(check_source(self.draft, self.file, require_evidence=True))
        with self.assertRaisesRegex(ValueError, "段落"):
            build(self.file, self.package, strict=True)
        self.assertIn("页码待核", build(self.file, self.package)["planView"]["memberDuties"][-1]["review"])

    def test_ungraded_requires_basis_and_keeps_common_workflow(self):
        self.draft["plan"].update(response_structure="ungraded", expected_levels=[],
                                  ungraded_basis=self.draft["levels"][0]["start"])
        self.config["levels"] = self.draft["levels"] = []
        for entries in self.config["workflow"].values():
            for row in entries:
                row["scope"][0].pop("levels", None)
        package = self.compile()
        self.assertEqual(evaluate(package, {})["status"], "UNGRADED")
        self.assertEqual(len(preview(package, None)["items"]), 2)
        view = build(self.file, self.package, strict=True)["planView"]
        self.assertTrue(view["ungradedBasis"])
        self.assertEqual(view["levels"], [])
        del self.draft["plan"]["ungraded_basis"]
        with self.assertRaises(ValueError):
            self.compile()

    def test_named_and_fifth(self):
        self.draft["plan"].update(response_structure="named", expected_levels=["紧急", "一般"])
        for row, label in zip(self.draft["levels"], ["紧急", "一般"]):
            row["name"] = label
        self.assertEqual(preview(self.compile(), 2)["level"], "一般")
        self.assertEqual(build(self.file, self.package, strict=True)["planView"]["levels"][0]["name"], "紧急")
        self.draft["plan"].update(response_structure="graded", expected_levels=["一级", "Ⅴ级"])
        for row, label in zip(self.draft["levels"], ["一级", "Ⅴ级"]):
            row["name"] = label
        self.config["levels"][1]["level"] = 5
        self.config["workflow"]["steps"][1]["scope"][0]["levels"] = [1, 5]
        self.assertEqual(preview(self.compile(), 5)["level"], "Ⅴ级")

    def test_group_specific_duties_and_inconsistent_match(self):
        self.draft["groups"][0]["unit_duties"] = [{**self.draft["member_duties"][0], "unit": "县级"}]
        self.compile()
        duties = build(self.file, self.package, strict=True)["planView"]["memberDuties"]
        self.assertEqual(duties[-1]["parent"], "现场组")
        self.draft["levels"][0]["match"] = "all"
        with self.assertRaisesRegex(ValueError, "组合"):
            self.compile()
