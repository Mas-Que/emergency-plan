"""Offline OCR for read-only previews. Evidence checks must use the original text layer."""
import hashlib
import re
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from documents import MAX_TEXT, PDF_IMAGE_REVIEW

REVIEW = "OCR 候选文字，逐页核对等级、数字、单位、时限和表格"
UNAVAILABLE = "需要本地中文 OCR，请安装 Tesseract 和 chi_sim，或在 macOS 安装 Swift 命令行工具"


def selected_pages(pages, mode):
    if mode == "off":
        return []
    if mode == "all":
        return list(range(1, len(pages) + 1))
    if mode == "auto":
        chosen = []
        for i, (_, rows, reason, _) in enumerate(pages, 1):
            text = "".join(rows)
            # Page numbers, stamps and short headers can mask a full-page scan.
            if (not any(c.isalpha() for c in text)
                    or (reason == PDF_IMAGE_REVIEW and sum(c.isalpha() for c in text) < 40)
                    or text.count("\ufffd") >= 5):
                chosen.append(i)
        return chosen
    chosen = set()
    for part in mode.split(","):
        match = re.fullmatch(r"([1-9]\d{0,2})(?:-([1-9]\d{0,2}))?", part)
        if not match:
            raise ValueError("请指定 --ocr auto、off、all 或物理页码，如 2,5-7")
        first, last = int(match[1]), int(match[2] or match[1])
        if not first <= last <= len(pages):
            raise ValueError("OCR 页码超出原件范围或顺序有误")
        chosen.update(range(first, last + 1))
    return sorted(chosen)


def command(args, timeout=60):
    return subprocess.run(args, capture_output=True, check=True, timeout=timeout).stdout.decode("utf-8")


def prepare_engine(folder):
    if not shutil.which("pdftoppm"):
        raise ValueError("扫描 PDF 需要 Poppler 的 pdftoppm")
    if sys.platform == "darwin" and shutil.which("swiftc"):
        binary = folder / "vision"
        try:
            command(["swiftc", Path(__file__).with_name("vision_ocr.swift"), "-o", binary], timeout=120)
            return "Apple Vision", (binary, [])
        except (OSError, subprocess.SubprocessError) as exc:
            if not shutil.which("tesseract"):
                raise ValueError("无法编译 Apple Vision 组件，请检查 Swift 命令行工具或安装中文 Tesseract") from exc
    if shutil.which("tesseract"):
        languages = command(["tesseract", "--list-langs"]).split()
        if "chi_sim" in languages:
            lang = "chi_sim+eng" if "eng" in languages else "chi_sim"
            return "Tesseract", ("tesseract", ["stdout", "-l", lang])
    raise ValueError(UNAVAILABLE)


def recognize(source, page, folder, engine):
    prefix = folder / f"page-{page}"
    image = prefix.with_suffix(".png")
    try:
        command(["pdftoppm", "-f", str(page), "-l", str(page), "-singlefile",
                 "-scale-to", "3400", "-png", source.resolve(), prefix])
        executable, options = engine
        return command([executable, image, *options])
    finally:
        image.unlink(missing_ok=True)


def scan_preview(source, pages, mode):
    selected = selected_pages(pages, mode)
    if not selected:
        return pages, None
    pages = pages.copy()
    digest = hashlib.sha256()
    with source.open("rb") as original:
        for block in iter(lambda: original.read(1024 * 1024), b""):
            digest.update(block)
    report = dict(mode=mode, engine=None, pages=[], sourceSha256=digest.hexdigest())
    size = sum(len(line) for _, rows, _, _ in pages for line in rows)
    with TemporaryDirectory(prefix="plan-ocr-") as temp:
        folder = Path(temp)
        try:
            report["engine"], engine = prepare_engine(folder)
            unavailable = ""
        except ValueError as exc:
            unavailable = str(exc)
        except (OSError, subprocess.SubprocessError):
            unavailable = "本地 OCR 初始化失败，请检查引擎和语言包"
        for page in selected:
            loc, rows, previous, fragments = pages[page - 1]
            entry = dict(page=page, status="failed")
            reason = unavailable
            if not unavailable:
                try:
                    text = recognize(source, page, folder, engine)
                    if any(c.isalpha() for c in text):
                        lines = text.splitlines()
                        size += sum(map(len, lines)) - sum(map(len, rows))
                        if size > MAX_TEXT:
                            raise ValueError("OCR 后预案文字超出处理上限")
                        rows = lines
                        entry.update(status="ocr", lines=lines)
                        reason = REVIEW
                    else:
                        entry["status"] = "unreadable"
                        reason = "OCR 未识别出正文，请确认空白页或检查图像方向与清晰度"
                except subprocess.TimeoutExpired:
                    reason = "页面渲染或 OCR 超时，请单页重试"
                except (OSError, subprocess.CalledProcessError, UnicodeDecodeError):
                    reason = "页面渲染或本地 OCR 失败，请检查引擎权限及原页"
            if entry["status"] != "ocr" and previous:
                reason += "；" + previous
            entry["reason"] = reason
            report["pages"].append(entry)
            pages[page - 1] = (loc, rows, reason, fragments)
    if not any(c.isalpha() for _, rows, _, _ in pages for line in rows for c in line):
        failed = next((p for p in report["pages"] if p["status"] == "failed"), report["pages"][0])
        raise ValueError(f"未读取到正文，第 {failed['page']} 页{failed['reason']}")
    return pages, report
