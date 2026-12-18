"""Regression tests for the reviewed extraction paths."""

import json
import os
import subprocess
import sys
import unittest
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from check_plan import require_distinct_output, review, validate
from extract_ofd import read_pages
from source_review import check_source, extraction_digest


def make_ofd(path, page_contents):
    with ZipFile(path, "w") as archive:
        archive.writestr("OFD.xml", "<OFD><DocBody><DocRoot>DOC/Document.xml</DocRoot></DocBody></OFD>")
        archive.writestr(
            "DOC/Document.xml",
            '<Document><CommonData><PageArea><PhysicalBox>0 0 200 250</PhysicalBox></PageArea>'
            '</CommonData><Pages><Page ID="1" BaseLoc="Page.xml"/></Pages></Document>',
        )
        archive.writestr("DOC/Page.xml", f"<Page><Content><Layer>{page_contents}</Layer></Content></Page>")


def text(content):
    return f'<TextObject Boundary="0 0 25 5"><TextCode>{content}</TextCode></TextObject>'


class SkillTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.original = self.root / "original.ofd"
        make_ofd(self.original, text("人员转移达到10人，县级先行报告。"))
        self.digest = sha256(self.original.read_bytes()).hexdigest()

    def draft(self):
        record = {
            "text": "人员转移达到10人，县级先行报告",
            "cite": "第1页",
            "evidence": [{"page": 1, "quote": "人员转移达到10人"}],
        }
        return {
            "plan": {
                "title": "试验预案", "doc_no": "试验1号", "source": "original.ofd",
                "source_status": "verified", "sha256": self.digest, "enabled": False,
                "issues": [], "expected_levels": ["一级", "二级"],
            },
            "levels": [
                {
                    "name": name, "match": "any", "conditions": [{**record, "id": condition}],
                    **{key: deepcopy(record) for key in ("start", "command", "dispatch", "termination")},
                }
                for name, condition in (("一级", "c1"), ("二级", "c2"))
            ],
            "steps": [
                {**record, "id": "s1", "trigger": "事件", "owner": "县级", "output": "首报", "mode": "immediate"},
                {
                    **record, "id": "s2", "trigger": "汇总", "owner": "州级", "output": "处置记录",
                    "mode": "gate", "depends_on": ["s1"],
                },
            ],
            "groups": [{**record, "name": "综合协调组", "activation": "设立", "lead": "州级", "members": ["州级"]}],
            "member_duties": [{**record, "unit": "水务局", "text": "单位专属职责"}],
        }

    def test_draft_cannot_self_authorize(self):
        data = self.draft()
        self.assertEqual(validate(data), [])
        data["plan"].update(enabled=True, release_evidence="同意")
        self.assertTrue(any("plan.enabled" in error for error in validate(data)))

    def test_missing_level_and_duplicate_criterion(self):
        data = self.draft()
        data["levels"].pop()
        data["levels"][0]["conditions"].append({**data["levels"][0]["conditions"][0], "id": "different"})
        errors = validate(data)
        self.assertTrue(any("登记的响应等级" in error for error in errors))
        self.assertTrue(any("重复判据" in error for error in errors))

    def test_step_references(self):
        data = self.draft()
        data["steps"][1]["depends_on"] = ["missing"]
        self.assertTrue(any("未登记前置步骤" in error for error in validate(data)))
        data["steps"][1]["depends_on"] = ["s1"]
        data["steps"][0]["depends_on"] = ["s2"]
        self.assertTrue(any("存在循环" in error for error in validate(data)))

    def test_source_and_citations(self):
        data = self.draft()
        self.assertEqual(check_source(data, self.original), [])
        data["plan"]["sha256"] = "0" * 64
        self.assertTrue(any("指纹" in error for error in check_source(data, self.original)))
        data["plan"]["sha256"] = self.digest
        first = data["levels"][0]["conditions"][0]
        first.update(cite="第999页", evidence=[{"page": 1, "quote": "达到99人"}])
        errors = check_source(data, self.original)
        self.assertTrue(any("页码超出" in error for error in errors))
        self.assertTrue(any("引文未匹配" in error for error in errors))

    def test_reviewed_inventory_and_threshold_change(self):
        data = self.draft()
        manifest = self.root / "coverage.json"
        manifest.write_text(json.dumps({
            "source_sha256": self.digest,
            "reviewed_extraction_sha256": extraction_digest(data),
            "levels": [
                {"name": "一级", "condition_ids": ["c1"]},
                {"name": "二级", "condition_ids": ["c2"]},
            ],
            "step_ids": ["s1", "s2"],
            "groups": ["综合协调组"],
            "member_duties": ["水务局"],
        }), encoding="utf-8")
        self.assertEqual(check_source(data, self.original, manifest), [])
        data["levels"][0]["conditions"][0]["text"] = "人员转移达到100人"
        self.assertTrue(any("内容指纹" in error for error in check_source(data, self.original, manifest)))
        data["levels"].pop()
        self.assertTrue(any("清单 levels" in error for error in check_source(data, self.original, manifest)))

    def test_evidence_check_with_unresolved_business_issues(self):
        data = self.draft()
        data["plan"].update(source_status="conflict", issues=["边界待核"])
        self.assertEqual(check_source(data, self.original, require_evidence=True), [])
        del data["steps"][0]["evidence"]
        self.assertEqual(check_source(data, self.original), [])
        errors = check_source(data, self.original, require_evidence=True)
        self.assertTrue(any("缺少结构化原文证据" in error for error in errors))

    def test_auditable_review(self):
        data = self.draft()
        condition = data["levels"][0]["conditions"][0]
        condition.update(match="all", linked_criteria=[{
            "text": "旱期按附件判断", "cite": "第1页", "id": "c1.1", "branch": "抗旱",
            "status": "待核", "review_note": "附表边界待核", "evidence": [{"page": 1, "quote": "县级先行报告"}],
        }])
        self.assertEqual(validate(data), [])
        content = review(data)
        for phrase in ("全部满足", "旱期按附件判断", "附表边界待核", "抗旱", "单位专属职责", "县级先行报告"):
            self.assertIn(phrase, content)
        condition["linked_criteria"][0]["cite"] = ""
        self.assertTrue(any("linked_criteria[1].cite" in error for error in validate(data)))

    def test_output_cannot_overwrite_inputs(self):
        data_file = self.root / "plan.json"
        data_file.write_text(json.dumps(self.draft()), encoding="utf-8")
        alias = self.root / "alias.md"
        os.link(data_file, alias)
        with self.assertRaises(ValueError):
            require_distinct_output(alias, [data_file])
        before = data_file.read_bytes()
        cli = Path(__file__).with_name("check_plan.py")
        result = subprocess.run(
            [sys.executable, str(cli), str(data_file), "--markdown", str(data_file)], capture_output=True, check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(data_file.read_bytes(), before)

    def test_scanned_body_with_selectable_title(self):
        mixed = self.root / "mixed.ofd"
        for image, expected in (("0 0 200 245", True), ("0 0 20 20", False)):
            make_ofd(mixed, text("附件四") + f'<ImageObject Boundary="{image}"/>')
            with ZipFile(mixed) as archive:
                page = next(read_pages(archive))
            self.assertIs(page["needs_ocr_or_review"], expected)
            self.assertEqual(page["lines"], ["附件四"])


if __name__ == "__main__":
    unittest.main()
