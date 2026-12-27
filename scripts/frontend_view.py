#!/usr/bin/env python3
"""从原件和可选的审阅业务包导出前端只读数据与字段缺口。"""
import argparse
import hashlib
import json
from pathlib import Path
from subprocess import SubprocessError
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from check_plan import require_distinct_output
from extract import run as extract
from skill_import import ensure, run as import_package
from web_source import read_web
from plan_review import annotate, markdown_review
from documents import read_document
from pdf_scan import scan_preview


def audit(result):
    view = result.get("planView")
    nodes = result["workflowNodes"]
    missing = {key: [n["id"] for n in nodes if not n.get(key)]
               for key in ("title", "stage", "mode", "trigger", "owner", "text", "output", "cite", "evidence")}
    missing["scope.phase"] = [n["id"] for n in nodes if not n.get("scope")
                              or any(not w.get("phase") for w in n["scope"])]
    if view:
        for key in ("groups", "memberDuties"):
            missing[key + ".scope"] = [r["id"] for r in view[key] if not r["scope"]]
    return dict(source="review" if view else "automatic", nodes=len(nodes),
                levels=len(view["levels"] if view else result["levels"]),
                criteria=sum(len(l["criteria"]) for l in view["levels"]) if view else
                sum(i["topic"] == "criteria" for i in result["items"]),
                groups=len(view["groups"]) if view else None, duties=len(view["memberDuties"]) if view else None,
                missing={k: v for k, v in missing.items() if v},
                reviewNodes=[n["id"] for n in nodes if n.get("review")],
                sourceStatus=view["sourceStatus"] if view else "pending")


def build(source, package=None, *, strict=False, ocr="auto"):
    kind = source.suffix.lower()[1:]
    preview_pdf = kind == "pdf" and not package and not strict
    ensure(preview_pdf or ocr in ("auto", "off"), "指定 OCR 页仅适用于 PDF 自动稿，核验须使用原件文字层")
    scan = None
    if kind in ("html", "htm", "shtml"):
        ensure(not package and not strict, "网页仅供离线初筛，正式核对请提供原件")
        title, pages, info = read_web(source)
        result = json.loads(extract(source, "html", title, pages=pages))
        result["webSource"] = dict(title=title, sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                                   published=next((v for k, v in info.items() if k.startswith("pub") and v), ""))
        result["issues"].append(dict(location="全文", reason="网页按清理后段号定位，请核对正文完整性、附件、发布层级和现行版本"))
    else:
        ensure(kind in ("docx", "ofd", "pdf"), "请选择 OFD、PDF、DOCX 原件或已保存的网页")
        try:
            pages = read_document(source.resolve(), kind)
        except FileNotFoundError as exc:
            if kind == "pdf" and source.is_file():
                raise ValueError("读取 PDF 需安装 Poppler 的 pdfinfo、pdftotext 和 pdfimages") from exc
            raise
        if preview_pdf:
            pages, scan = scan_preview(source, pages, ocr)
        result = json.loads(extract(source, kind, source.name, pages=pages))
    if scan:
        result["pdfScan"] = scan
        # A scanned heading can also change the scope of later, text-only pages.
        for row in result["items"] + result["workflowNodes"]:
            row["review"] = "；".join(filter(None, [row.get("review"), "涉及扫描或未读页，须对照原件"]))
    if not package:
        annotate(pages, result)
    result.update(readOnly=True, preview_only=True)
    if package:
        imported = import_package(source, package, kind)
        result.update(planView=imported["planView"], workflowNodes=imported["workflowNodes"])
        if strict:
            ensure(imported["skill"]["evidenceMode"] != "body", "Word 审阅包须按段落标注引文")
    for node in result["workflowNodes"]:
        if node.pop("triggerExpression", None) is not None:
            node["requiresTrigger"] = True
        node["dispatchAllowed"] = False
    result["fieldAudit"] = audit(result)
    if strict:
        ensure(package and not result["fieldAudit"]["missing"],
               "严格导出须提供业务包并补齐字段，请先查看普通导出的 fieldAudit.missing")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("package", type=Path, nargs="?")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--review-markdown", type=Path, help="同时写出分级、量值和分动作核对表，仅供自动稿人工复核")
    parser.add_argument("--strict", action="store_true", help="要求完整展示字段，仍保留待核项")
    parser.add_argument("--ocr", default="auto", help="PDF 自动稿按需识别 auto，关闭 off，全部 all，或物理页码 2,5-7")
    args = parser.parse_args()
    try:
        require_distinct_output(args.output, [args.source, args.package])
        if args.review_markdown:
            ensure(not args.package and not args.strict, "核对表只用于自动初筛，正式业务包请核对其原文审阅稿")
            require_distinct_output(args.review_markdown, [args.source, args.package, args.output])
        result = build(args.source, args.package, strict=args.strict, ocr=args.ocr)
        output = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
        if "pdfScan" in result:
            ensure(len(output.encode("utf-8")) <= 12 * 1024 * 1024, "扫描预览超过处理上限，请拆分原件")
            scanned = result["pdfScan"]["pages"]
            missed = [str(p["page"]) for p in scanned if p["status"] != "ocr"]
            print(f"OCR 识别 {len(scanned) - len(missed)} 页，识别结果需对照原件复核")
            if missed:
                print("未识别页码 " + "、".join(missed) + "，原因见 pdfScan.pages")
        if args.review_markdown:
            args.review_markdown.write_text(markdown_review(result), encoding="utf-8")
        args.output.write_text(output, encoding="utf-8")
        report = result["fieldAudit"]
        print(f"只读预览，{report['levels']} 个等级，{report['nodes']} 个节点，"
              f"{len(report['missing'])} 类字段缺口，{len(report['reviewNodes'])} 个节点附待核说明")
    except (OSError, ValueError, BadZipFile, ParseError, SubprocessError, KeyError, TypeError, RecursionError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
