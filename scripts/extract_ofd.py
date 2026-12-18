#!/usr/bin/env python3
"""Read OFD page text and, optionally, its coordinates without unpacking files."""

import argparse
import json
import math
import posixpath
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile


XML_LIMIT = 32 * 1024 * 1024
LINE_TOLERANCE_MM = 0.8
COLUMN_GAP_MM = 7
PAGE_NUMBER = re.compile(r"\s*[-—]?\s*\d+\s*[-—]?\s*")
SPARSE_TEXT_LIMIT = 80
LARGE_IMAGE_FRACTION = 0.4


@dataclass
class Fragment:
    x: float
    y: float
    right: float
    text: str


def archive_path(location, referring_file=""):
    """Resolve an OFD package location without referring to the host filesystem."""
    raw = location.strip()
    if not raw or "\\" in raw or ":" in raw:
        raise ValueError(f"无效的 OFD 包内路径：{location!r}")
    target = posixpath.normpath(
        raw.lstrip("/") if raw.startswith("/") else
        posixpath.join(posixpath.dirname(referring_file), raw)
    )
    if target in {".", ".."} or target.startswith("../"):
        raise ValueError(f"OFD 引用超出包范围：{location!r}")
    return target


def read_xml(archive, filename):
    member = archive.getinfo(filename)
    if member.file_size > XML_LIMIT:
        raise ValueError(f"OFD XML 超出读取上限：{filename}")
    source = archive.read(member)
    if b"<!DOCTYPE" in source.replace(b"\0", b"").upper():
        raise ValueError(f"OFD XML 使用了不支持的文档类型声明：{filename}")
    return ET.fromstring(source)


def read_fragments(page):
    for obj in page.findall(".//{*}TextObject"):
        x, y, width, _ = map(float, obj.attrib["Boundary"].split())
        a, b, c, d, e, f = map(float, obj.get("CTM", "1 0 0 1 0 0").split())
        for code in obj.findall("{*}TextCode"):
            text = "".join(code.itertext())
            if not text:
                continue
            dx, dy = float(code.get("X", "0")), float(code.get("Y", "0"))
            origin_x = x + a * dx + c * dy + e
            origin_y = y + b * dx + d * dy + f
            yield Fragment(origin_x, origin_y, x + width, text)


def assemble_lines(fragments):
    lines = []
    baseline = None
    for part in sorted(fragments, key=lambda item: item.y):
        if baseline is None or part.y - baseline > LINE_TOLERANCE_MM:
            lines.append([])
            baseline = part.y
        lines[-1].append(part)

    for line in lines:
        previous_right = None
        text = ""
        for part in sorted(line, key=lambda item: item.x):
            if previous_right is not None and part.x - previous_right >= COLUMN_GAP_MM:
                text += "\t"
            text += part.text
            previous_right = max(previous_right, part.right) if previous_right is not None else part.right
        yield text.rstrip()


def rectangle(value):
    if not value:
        return None
    try:
        x, y, width, height = map(float, value.split())
    except ValueError:
        return None
    right, bottom = x + width, y + height
    if not (right > x and bottom > y and all(map(math.isfinite, (x, y, right, bottom)))):
        return None
    return x, y, right, bottom


def image_fraction(page_box, image_boxes):
    left, top, right, bottom = page_box
    clipped = []
    for x1, y1, x2, y2 in image_boxes:
        x1, y1, x2, y2 = max(left, x1), max(top, y1), min(right, x2), min(bottom, y2)
        if x1 < x2 and y1 < y2:
            clipped.append((x1, y1, x2, y2))

    # Count each covered area once, including when a page scan is made of tiles.
    edges = sorted({edge for box in clipped for edge in (box[0], box[2])})
    area = 0
    for x1, x2 in zip(edges, edges[1:]):
        spans = sorted((y1, y2) for start, y1, end, y2 in clipped if start < x2 and end > x1)
        covered_to = top
        for y1, y2 in spans:
            area += (x2 - x1) * max(0, y2 - max(y1, covered_to))
            covered_to = max(covered_to, y2)
    return area / ((right - left) * (bottom - top))


def page_review_reason(lines, images, page_box):
    body = [line for line in lines if line.strip() and not PAGE_NUMBER.fullmatch(line)]
    if not body:
        return "无正文文字层，需看原页或 OCR"
    if not images:
        return None

    characters = sum(char.isalnum() for line in body for char in line)
    boxes = [rectangle(image.get("Boundary")) for image in images]
    if page_box is not None:
        coverage = image_fraction(page_box, (box for box in boxes if box is not None))
        if coverage >= LARGE_IMAGE_FRACTION:
            return f"图像覆盖约 {coverage:.0%} 版面，图像文字未解析，请核对原页"
    if characters < SPARSE_TEXT_LIMIT and (page_box is None or None in boxes):
        return "文字层稀疏且含图像，无法确认图像覆盖范围，需看原页或 OCR"
    return None


def read_pages(archive):
    package = read_xml(archive, "OFD.xml")
    roots = package.findall("{*}DocBody/{*}DocRoot")
    if not roots:
        raise ValueError("OFD.xml 未列出 DocRoot。")
    for document_no, root in enumerate(roots, 1):
        filename = archive_path(root.text or "")
        doc = read_xml(archive, filename)
        refs = doc.findall("{*}Pages/{*}Page")
        if not refs:
            raise ValueError(f"OFD 文档未列出页面：{filename}")
        default_box = rectangle(doc.findtext("{*}CommonData/{*}PageArea/{*}PhysicalBox"))
        for page_no, ref in enumerate(refs, 1):
            location = archive_path(ref.attrib["BaseLoc"], filename)
            page = read_xml(archive, location)
            fragments = list(read_fragments(page))
            lines = list(assemble_lines(fragments))
            images = page.findall(".//{*}ImageObject")
            page_box = rectangle(page.findtext("{*}Area/{*}PhysicalBox")) or default_box
            review_reason = page_review_reason(lines, images, page_box)
            yield {
                "document": document_no,
                "page": page_no,
                "page_id": ref.get("ID"),
                "image_objects": len(images),
                "needs_ocr_or_review": review_reason is not None,
                "review_reason": review_reason,
                "lines": lines,
                "fragments": [asdict(fragment) for fragment in fragments],
            }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="OFD 原件路径")
    parser.add_argument("--layout-json", type=Path, help="可选的版面坐标 JSON 输出路径")
    args = parser.parse_args()
    try:
        if args.layout_json and (
            args.layout_json.resolve() == args.input.resolve()
            or (args.layout_json.exists() and args.input.exists() and args.layout_json.samefile(args.input))
        ):
            raise ValueError("版面 JSON 输出路径须与 OFD 原件不同。")
        layout = []
        with ZipFile(args.input) as archive:
            for record in read_pages(archive):
                heading = f"[D{record['document']} P{record['page']}]"
                if record["needs_ocr_or_review"]:
                    heading += f" [{record['review_reason']}]"
                    print(heading, file=sys.stderr)
                if record["document"] > 1 or record["page"] > 1:
                    print("\f", end="")
                print(heading)
                print("\n".join(record["lines"]))
                if args.layout_json:
                    layout.append(record)
        if args.layout_json:
            args.layout_json.write_text(json.dumps(layout, ensure_ascii=False), encoding="utf-8")
    except (OSError, KeyError, ValueError, ET.ParseError, BadZipFile) as exc:
        parser.exit(2, f"OFD 提取失败：{exc}\n")


if __name__ == "__main__":
    main()
