"""Synthetic scans. No external OCR engine or public plan is required to run these tests."""
import hashlib
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from documents import PDF_IMAGE_REVIEW, pdf_pages
from frontend_view import build
from pdf_scan import prepare_engine, recognize, scan_preview, selected_pages
from skill_import import check_evidence, source_pages


COVER = "青岚县供水应急预案\n应急响应分为一级、二级、三级。"
BODY = "三、三级响应\n县指挥部决定启动三级响应。\n值班室应在接报后30分钟内向县政府报告情况。"


def page(number, text="", reason=None):
    return f"第 {number} 页", text.splitlines(), reason, []


class ScanTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "演练.pdf"
        self.source.write_bytes(b"%PDF-1.7\n")
        self.pages = [page(1, COVER), page(2, "1", PDF_IMAGE_REVIEW), page(3)]

    def test_text_layer_page_boundaries(self):
        with patch("documents.local_command", side_effect=["Pages: 3", "封面\f1\f\f", "2 0 image 800 1600"]):
            pages = list(pdf_pages(self.source))
        self.assertEqual(pages[1], self.pages[1])
        self.assertEqual(pages[2][0], "第 3 页")
        with patch("documents.local_command", side_effect=["Pages: 3", "封面\f", ""]):
            with self.assertRaisesRegex(ValueError, "物理页数"):
                list(pdf_pages(self.source))

    def test_auto_avoids_duplicate_text_and_rescans_partial_headers(self):
        pages = self.pages + [page(4, "附件", PDF_IMAGE_REVIEW), page(5, BODY * 2, PDF_IMAGE_REVIEW),
                              page(6, "错误" + "\ufffd" * 6)]
        self.assertEqual(selected_pages(pages, "auto"), [2, 3, 4, 6])
        self.assertEqual(selected_pages(pages, "all"), list(range(1, 7)))
        self.assertEqual(selected_pages(pages, "4,1-2,4"), [1, 2, 4])
        for invalid in ("0", "-1", "2-1", "1,2,", "7", "bad"):
            with self.subTest(invalid), self.assertRaises(ValueError):
                selected_pages(pages, invalid)

    def test_text_only_and_off_skip_engine(self):
        with patch("pdf_scan.prepare_engine") as setup:
            self.assertEqual(scan_preview(self.source, self.pages[:1], "auto"), (self.pages[:1], None))
            self.assertEqual(scan_preview(self.source, self.pages, "off"), (self.pages, None))
            setup.assert_not_called()

    @patch("pdf_scan.prepare_engine", return_value=("mock", None))
    def test_mixed_review_and_provenance(self, setup):
        with patch("frontend_view.read_document", return_value=self.pages), \
                patch("pdf_scan.recognize", side_effect=[BODY, ""]) as read:
            result = build(self.source)
        self.assertEqual([call.args[1] for call in read.call_args_list], [2, 3])
        report = result["pdfScan"]
        self.assertEqual(report["sourceSha256"], hashlib.sha256(self.source.read_bytes()).hexdigest())
        self.assertEqual([(p["page"], p["status"]) for p in report["pages"]], [(2, "ocr"), (3, "unreadable")])
        self.assertEqual(report["pages"][0]["lines"], BODY.splitlines())
        self.assertEqual(result["metadata"]["pageCount"], 3)
        self.assertTrue(result["readOnly"] and result["preview_only"])
        self.assertEqual(result["fieldAudit"]["sourceStatus"], "pending")
        self.assertTrue(result["workflowNodes"])
        self.assertTrue(all(n["review"] and not n["dispatchAllowed"] for n in result["workflowNodes"]))
        self.assertTrue(any(ref["location"] == "第 2 页" and "30分钟" in ref["quote"]
                            for item in result["items"] for ref in item["sources"]))
        self.assertEqual(self.pages[1][1], ["1"])

    @patch("pdf_scan.prepare_engine", return_value=("mock", None))
    def test_targeted_replacement_and_timeout(self, setup):
        with patch("pdf_scan.recognize", side_effect=[BODY, subprocess.TimeoutExpired("ocr", 60)]):
            pages, report = scan_preview(self.source, self.pages, "1-2")
        self.assertEqual(pages[0][1], BODY.splitlines())
        self.assertEqual(pages[1][1], ["1"])
        self.assertIn("超时", pages[1][2])
        self.assertEqual(report["pages"][1]["status"], "failed")
        self.assertEqual(pages[2], self.pages[2])

    @patch("pdf_scan.prepare_engine", side_effect=ValueError("缺少中文 OCR"))
    def test_missing_engine_does_not_hide_gaps(self, setup):
        pages, report = scan_preview(self.source, self.pages, "auto")
        self.assertEqual(pages[0], self.pages[0])
        self.assertIn("缺少中文", pages[1][2])
        self.assertIsNone(report["engine"])
        with self.assertRaisesRegex(ValueError, "缺少中文"):
            scan_preview(self.source, [page(1)], "auto")

    @patch("pdf_scan.prepare_engine", return_value=("mock", None))
    def test_blank_and_text_limit(self, setup):
        with patch("pdf_scan.recognize", return_value="— 1 —"), self.assertRaisesRegex(ValueError, "未识别出正文"):
            scan_preview(self.source, [page(1)], "auto")
        with patch("pdf_scan.MAX_TEXT", 4), patch("pdf_scan.recognize", return_value=BODY), \
                self.assertRaisesRegex(ValueError, "超出处理上限"):
            scan_preview(self.source, [page(1)], "auto")

    def test_review_never_accepts_ocr_as_original(self):
        with patch("documents.pdf_pages", return_value=[page(1)]), patch("pdf_scan.prepare_engine") as setup:
            original = source_pages(self.source, "pdf", None)
            record = dict(text=BODY, cite="第1页", evidence=[dict(page=1, quote="启动三级响应")])
            with self.assertRaisesRegex(ValueError, "引文与原件不符"):
                check_evidence(record, original, False)
            for kwargs in ({"package": self.root / "review.json"}, {"strict": True}):
                with self.assertRaisesRegex(ValueError, "文字版"):
                    build(self.source, **kwargs)
                with self.assertRaisesRegex(ValueError, "自动稿"):
                    build(self.source, ocr="all", **kwargs)
            setup.assert_not_called()

    @patch("pdf_scan.sys.platform", "linux")
    @patch("pdf_scan.shutil.which", return_value="found")
    def test_tesseract_language_and_cleanup(self, which):
        with patch("pdf_scan.command", return_value="eng\n"):
            with self.assertRaisesRegex(ValueError, "chi_sim"):
                prepare_engine(self.root)
        with patch("pdf_scan.command", side_effect=["chi_sim\neng\n", "", BODY]) as run:
            name, engine = prepare_engine(self.root)
            image = self.root / "page-2.png"
            image.touch()
            self.assertEqual(recognize(self.source, 2, self.root, engine), BODY)
            self.assertEqual(name, "Tesseract")
            self.assertEqual(run.call_args.args[0], ["tesseract", image, "stdout", "-l", "chi_sim+eng"])
            self.assertFalse(image.exists())


if __name__ == "__main__":
    unittest.main()
