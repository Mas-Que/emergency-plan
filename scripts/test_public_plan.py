"""Public HTML stays inert and separate from formal plan packages."""
import hashlib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from benchmark_plans import cited, replay
from frontend_view import build
from response_review import review_scope


class PublicPlanTest(unittest.TestCase):
    def test_local_clues_never_replace_declared_ranks_or_confer_authority(self):
        pages = [("第 2 页", ["市级响应分为一级、二级。", "启动二级响应由市政府决定。",
                            "三级响应，原则上由县人民政府组织实施。", "市政府建议启动四级响应。",
                            "县政府立即启动二级响应。", "市政府要求县政府启动四级响应。"], None, [])]
        result = dict(metadata=dict(planName="某市供水预案", planLevel="市级"), levels=["Ⅰ级", "Ⅱ级", "Ⅲ级", "Ⅳ级"])
        review = review_scope(pages, result)
        self.assertEqual(review["localCandidates"], ["Ⅰ级", "Ⅱ级"])
        self.assertEqual(review["otherCandidates"], ["Ⅱ级", "Ⅲ级"])
        self.assertEqual(review["sharedOrConflicting"], ["Ⅱ级"])
        self.assertTrue(review["reviewRequired"])
        self.assertEqual(len(result["levels"]), 4)
        self.assertTrue(all(c["quote"] == pages[0][1][c["line"] - 1] for c in review["clues"]))

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder / "plan.html"
        self.html = """<html><head><title>网页标题</title>
        <meta name="ArticleTitle" content="关于印发《某县供水应急预案》的通知">
        <meta name="PubDate" content="2025-12-01"></head>
        <body><script>应急响应分为一级、二级、三级。</script>
        <p>一、总则</p><p>根据《国家突发事件总体应急预案》制定本预案。</p>
        <p>""" + "相关部门按照职责落实准备工作。" * 56 + """</p>
        <p>二、应急响应</p><p>5 县级应急响应</p><p>5.1 Ⅲ级响应</p>
        <p>值班室向县政府报告情况。</p><table><tr><td>Ⅰ级响应</td></tr></table>
        <footer>Ⅱ级响应</footer></body></html>"""
        self.path.write_text(self.html, encoding="utf-8")
        self.row = dict(id="sample", level="county", kind="html", url="https://example.gov.cn/test",
                        sha256=hashlib.sha256(self.path.read_bytes()).hexdigest(), split="test",
                        expected=dict(levels=[3], stage="report", action="值班室向县政府报告情况"))

    def test_preview_preserves_source_and_ignores_scripts_tables_and_referenced_plan(self):
        result = build(self.path)
        self.assertEqual(result["metadata"]["planName"], "某县供水应急预案")
        self.assertEqual(result["metadata"]["planLevel"], "县级")
        self.assertEqual(result["metadata"]["effectiveDate"], "")
        self.assertEqual(result["webSource"]["published"], "2025-12-01")
        self.assertTrue(result["readOnly"] and result["preview_only"])
        self.assertEqual(result["levels"], ["Ⅲ级"])
        self.assertTrue(any("表格" in i["reason"] for i in result["issues"]))
        self.assertTrue(result["workflowNodes"][0]["evidence"][0]["location"].startswith("网页第"))
        for package, strict in [(None, True), (self.folder / "package.json", False)]:
            with self.assertRaisesRegex(ValueError, "离线初筛"):
                build(self.path, package, strict=strict)

    def test_rejects_commentary_and_incomplete_notice(self):
        for html in [self.html.replace("关于印发", "政策解读"), "<title>预案</title>详见附件"]:
            self.path.write_text(html, encoding="utf-8")
            with self.assertRaises(ValueError):
                build(self.path)

    def test_replay_guards_hash_labels_host_and_evidence(self):
        (self.folder / "sample").write_bytes(self.path.read_bytes())
        row = self.row
        measured = replay([row], self.folder)["results"][0]
        self.assertTrue(measured["levelMatch"] and measured["actionMatch"] and measured["tierMatch"])
        with self.assertRaisesRegex(ValueError, "原件已变化"):
            replay([dict(row, sha256="0" * 64)], self.folder)
        with self.assertRaisesRegex(ValueError, "来源站点有重叠"):
            replay([row, dict(row, split="dev", id="second", sha256="0" * 64)], self.folder)
        with self.assertRaisesRegex(ValueError, "不在原文"):
            replay([dict(row, expected=dict(row["expected"], action="其他来源的动作"))], self.folder)
        self.assertFalse(cited({"页": "甲乙"}, dict(location="页", quote="乙\n甲")))
        self.assertFalse(cited({"页": "甲乙"}, dict(location="其他页", quote="甲")))
        self.assertTrue(cited({"页": "甲,乙丙"}, dict(location="页", quote="甲，\n丙")))
