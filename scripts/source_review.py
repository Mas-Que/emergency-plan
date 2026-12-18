"""Cross-check source evidence and an independently reviewed coverage list."""

import json
import re
from hashlib import sha256
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from check_plan import compact, iter_conditions, iter_records
from extract_ofd import read_pages

CITED_PAGES = re.compile(r"第([\d、—–\-~～至，,和及]+)页")


def extraction_digest(data):
    canonical = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(canonical.encode("utf-8")).hexdigest()


def coverage_errors(data, coverage, source_digest):
    if not isinstance(coverage, dict):
        return ["独立核对清单须为对象"]
    errors = []
    if coverage.get("source_sha256") != source_digest:
        errors.append("独立核对清单未与本次原件指纹匹配")
    if coverage.get("reviewed_extraction_sha256") != extraction_digest(data):
        errors.append("拆解内容与独立核对时的内容指纹不匹配")
    if data["plan"]["source_status"] != "verified" or data["plan"]["issues"]:
        errors.append("来源或条款尚有未决项，只适用原件核对模式")
    levels = [
        {"name": level["name"], "condition_ids": [item.get("id") for item in iter_conditions(level["conditions"])]}
        for level in data["levels"]
    ]
    for expected, level in zip(levels, data["levels"]):
        if not all(expected["condition_ids"]):
            errors.append(f"{level['name']}的每条判据及子判据须有 ID")
        if "match" not in level:
            errors.append(f"{level['name']}须明确本级判据组合")
        for item in iter_conditions(level["conditions"]):
            if item.get("linked_criteria") and "match" not in item:
                errors.append(f"{item['cite']} 的子判据须明确组合逻辑")
    steps = [step.get("id") for step in data["steps"]]
    if not all(steps):
        errors.append("每个流程步骤须有 ID")
    for key, actual in (
        ("levels", levels), ("step_ids", steps), ("groups", [group["name"] for group in data["groups"]]),
        ("member_duties", [duty["unit"] for duty in data.get("member_duties", [])]),
    ):
        if coverage.get(key) != actual:
            errors.append(f"独立核对清单 {key} 与拆解不一致")
    for record in iter_records(data):
        if record.get("status", "verified") not in ("verified", "confirmed", "已核"):
            errors.append(f"{record['cite']} 仍有未决的条目状态 {record['status']}")
    return errors + evidence_errors(data)


def evidence_errors(data):
    errors = [f"{record['cite']} 缺少结构化原文证据：{record['text'][:36]}"
              for record in iter_records(data) if not record.get("evidence")]
    for group in data["groups"]:
        duties = group.get("unit_duties", [])
        if duties and (not isinstance(duties, list) or any(not isinstance(duty, dict) for duty in duties)):
            errors.append(f"{group['name']}的单位专属职责须逐条附出处和证据")
    return errors


def check_source(data, source, coverage_path=None, *, require_evidence=False):
    with source.open("rb") as origin:
        digest = sha256()
        for block in iter(lambda: origin.read(1024 * 1024), b""):
            digest.update(block)
        source_digest = digest.hexdigest()
        if data["plan"].get("sha256", "").lower() != source_digest:
            return ["plan.sha256 缺失或与提供的原件指纹不匹配"]
        if source.suffix.lower() in (".pdf", ".docx"):
            from skill_import import source_pages, check_evidence
            kind = source.suffix.lower()[1:]
            pages = source_pages(source, kind, None)
            errors = []
            if kind == "pdf" and any(data["plan"].get(key, len(pages)) != len(pages)
                                      for key in ("physical_pages", "page_count")):
                errors.append("PDF 物理页数不一致")
            for record in iter_records(data):
                if record.get("evidence"):
                    if kind == "docx" and (require_evidence or coverage_path) and any(
                            "paragraph" not in ref for ref in record["evidence"]):
                        errors.append(f"{record['cite']} 缺少可验证的 Word 段落号")
                    try:
                        check_evidence(record, pages, kind == "docx")
                    except ValueError as exc:
                        errors.append(str(exc))
            if coverage_path:
                errors.extend(coverage_errors(data, json.loads(coverage_path.read_text(encoding="utf-8")), source_digest))
            elif require_evidence:
                errors.extend(evidence_errors(data))
            return errors
        try:
            with ZipFile(origin) as archive:
                pages = {(p["document"], p["page"]): p for p in read_pages(archive)}
        except (BadZipFile, KeyError, ParseError) as exc:
            return [f"OFD 原件无法核对：{exc}"]

    errors = []
    for key in ("physical_pages", "page_count"):
        if key in data["plan"] and data["plan"][key] != len(pages):
            errors.append(f"plan.{key} 与原件物理总页数 {len(pages)} 不一致")
    page_text = {location: compact("".join(page["lines"])) for location, page in pages.items()}
    for record in iter_records(data):
        cite = record["cite"]
        for match in CITED_PAGES.finditer(compact(cite)):
            numbers = [int(page) for page in re.findall(r"\d+", match[1])]
            if any(page < 1 or page > len(pages) for page in numbers):
                errors.append(f"引文页码超出原件范围：{cite}")
        for evidence in record.get("evidence", []):
            if "page" not in evidence:
                errors.append(f"OFD 引文须按页定位：{cite}")
                continue
            location = (evidence.get("doc", 1), evidence["page"])
            label = f"D{location[0]} P{location[1]}"
            if location not in page_text:
                errors.append(f"原件中没有引文页 {label}：{cite}")
            elif compact(evidence["quote"]) not in page_text[location]:
                errors.append(f"引文未匹配 {label} 可提取正文，请核对原页：{cite}")
    if require_evidence and not coverage_path:
        errors.extend(evidence_errors(data))
    if coverage_path:
        coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
        errors.extend(coverage_errors(data, coverage, source_digest))
    return errors
