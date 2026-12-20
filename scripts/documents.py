import re
import subprocess
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from extract_ofd import read_pages

MAX_PAGES = 300
MAX_TEXT = 2_000_000
PDF_IMAGE_REVIEW = "包含大幅图像，图像中的表格或条款未提取"
NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def local_command(tool, args, *, errors="strict"):
    return subprocess.run([tool, *args], capture_output=True, timeout=22, check=True).stdout.decode("utf-8", errors=errors)


def ofd_pages(path):
    with ZipFile(path) as archive:
        if sum(item.file_size for item in archive.infolist()) > 128 * 1024 * 1024:
            raise ValueError("OFD 解压后超过处理上限")
        for number, page in enumerate(read_pages(archive), 1):
            if number > MAX_PAGES:
                raise ValueError("文件超过 300 页处理上限")
            yield (f"文档 {page['document']} 第 {page['page']} 页", page["lines"],
                   page["review_reason"], page["fragments"])


def pdf_pages(path):
    # Windows pdfinfo can emit localized metadata in the system code page. Only the ASCII page count is used.
    counts = local_command("pdfinfo", [str(path)], errors="replace")
    number = re.search(r"^Pages:\s+(\d+)", counts, re.M)
    if not number or int(number[1]) > MAX_PAGES:
        raise ValueError("无法确认 PDF 页数或超过 300 页上限")
    content = local_command("pdftotext", ["-enc", "UTF-8", "-layout", str(path), "-"])
    image_list = local_command("pdfimages", ["-list", str(path)])
    image_pages = set()
    for row in image_list.splitlines():
        fields = row.split()
        if len(fields) >= 5 and fields[0].isdigit() and fields[2] == "image" and fields[3].isdigit() and fields[4].isdigit():
            if int(fields[3]) >= 480 and int(fields[4]) >= 350:
                image_pages.add(int(fields[0]))
    pages = content.split("\f")
    if pages[-1] == "" and len(pages) > int(number[1]):
        pages.pop()
    if len(pages) != int(number[1]):
        raise ValueError("PDF 文字层与物理页数不一致，请检查原件分页")
    for i, page in enumerate(pages, 1):
        chars = sum(c.isalnum() for c in re.sub(r"(?m)^\s*[-—]?\s*\d+\s*[-—]?\s*$", "", page))
        reason = "没有可读取的正文文字层" if not chars else None
        if i in image_pages:
            reason = PDF_IMAGE_REVIEW
        yield f"第 {i} 页", page.splitlines(), reason, []


def saved_page_count(path):
    # Word stores its last pagination separately from the body. Missing properties are common.
    with ZipFile(path) as archive:
        if "docProps/app.xml" not in archive.namelist():
            return None
        info = archive.getinfo("docProps/app.xml")
        if info.file_size > 256 * 1024:
            return None
        raw = archive.read(info)
        if b"<!DOCTYPE" in raw.replace(b"\0", b"").upper():
            return None
        try:
            count = ET.fromstring(raw).findtext("{*}Pages", "").strip()
        except ET.ParseError:
            return None
        return int(count) if re.fullmatch(r"[1-9]\d{0,5}", count) else None


def docx_pages(path):
    with ZipFile(path) as file:
        member = file.getinfo("word/document.xml")
        if member.file_size > 24 * 1024 * 1024:
            raise ValueError("Word 正文超过处理上限")
        content = file.read(member)
        if b"<!DOCTYPE" in content.replace(b"\0", b"").upper():
            raise ValueError("Word 使用不支持的 XML 声明")
        root = ET.fromstring(content)
        table_paragraphs = {p for cell in root.iter(NS + "tc") for p in cell.iter(NS + "p")}
        in_table = False
        for i, p in enumerate(root.iter(NS + "p"), 1):
            if i > 15000:
                raise ValueError("Word 段落超出处理上限")
            line = "".join(node.text or "" for node in p.iter(NS + "t"))
            images = any(p.find(".//" + NS + tag) is not None for tag in ("drawing", "pict", "object"))
            if p in table_paragraphs:
                yield f"第 {i} 段（表格）", [line], "表格单元格的行列关系待核" if not in_table else None, []
            else:
                yield f"第 {i} 段", [line], "含图像或嵌入内容，未读取" if images else None, []
            in_table = p in table_paragraphs
        extra = {n.split("/")[1] for n in file.namelist() if n.startswith(("word/embeddings/", "word/footnotes", "word/endnotes", "word/header", "word/footer"))}
        if extra:
            yield "Word 附属内容", [], "附属文字或内嵌附件需要对照原件", []


def read_document(path: Path, kind):
    if kind == "doc-text":
        raw = path.read_text(encoding="utf-8")
        return [("Word 正文", raw.splitlines(), "旧版 Word 仅提取正文文字，图像或附件请对照原件", [])]
    with path.open("rb") as source:
        magic = source.read(8)
    expected = {"ofd": b"PK\x03\x04", "docx": b"PK\x03\x04", "pdf": b"%PDF-"}
    if kind not in expected or not magic.startswith(expected[kind]):
        raise ValueError("文件内容与扩展名不一致")
    if kind == "ofd":
        pages = list(ofd_pages(path))
    elif kind == "pdf":
        pages = list(pdf_pages(path))
    else:
        pages = list(docx_pages(path))
    if sum(len(line) for _, lines, _, _ in pages for line in lines) > MAX_TEXT:
        raise ValueError("预案文字超出处理上限")
    return pages
