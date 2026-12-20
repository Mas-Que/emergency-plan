import json
import re
import sys
from pathlib import Path
from subprocess import CalledProcessError, TimeoutExpired
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from documents import read_document, saved_page_count
from rules import extract, source_refs, compact
from native_workflow import native_nodes
from datetime import date

RULE_VERSION = "1.5.0"


def _plan_identity(name):
    # A geographic name in the website footer or a cited superior plan is not the issuing tier.
    prefix = re.split(r"突发|应对|处置|总体|应急|人民政府|防汛|重污染|自然灾害|森林|市场|城市", name)[0]
    if re.match(r"^国家", name):
        return "国家级"
    if re.match(r"^(北京|天津|上海|重庆)市", name) and not re.search(r"区|县", prefix[3:]):
        return "省级"
    province = re.match(r"^.{1,10}?(?:自治区|省)", prefix)
    area = prefix[province.end():] if province else prefix
    if re.search(r"乡|镇|街道", area):
        return ""
    if re.match(r"^.{1,12}?(?:县|旗|(?<!地)区)", area):
        return "县级"
    if re.match(r"^.{1,12}?州(?!市)", area):
        return "州级"
    # 市 can be a prefecture or county-level city. Do not infer dispatch jurisdiction.
    if re.match(r"^.{1,10}?市", area):
        return "市级"
    return "省级" if province else ""


def metadata(pages, kind, number, items, source_title=""):
    lines = [(loc, i, raw) for loc, rows, _, _ in pages for i, raw in enumerate(rows, 1) if raw.strip()]
    cover = lines[:30]
    if kind == "html":
        cover = [("网页标题", 1, source_title)] if source_title else []
    text = re.split(r"编制依据|制定依据|根据《|依据《", "".join(compact(r[2]) for r in cover))[0]
    result = {"pageCount": len(pages) if kind in ("pdf", "ofd") else None}
    title = re.search(r"《([^《》]{2,75}?预案(?:[（(][^》]{1,24}[）)])?)》", text)
    if not title and kind == "html":
        title = re.match(r"([^_—|<>《》。]{2,65}?预案(?:[（(].{1,24}[）)])?)",
                         re.split(r"印发|发布|修订印发", text)[-1].strip())
    if not title and kind != "html":
        title = next((m for r in cover if (m := re.fullmatch(
            r"([^，。；：《》]{2,65}预案(?:[（(].{1,24}[）)])?)", compact(r[2])))), None)
    name = title[1] if title else ""
    scope = re.search(r"^(?:预案等级|预案层级)[：:](国家级|省级|州级|市级|县级|区级|乡镇级)", "\n".join(compact(r[2]) for r in cover), re.M)
    level = scope[1] if scope else _plan_identity(name)
    pub = next((m[1] for r in cover[:12] if (m := re.fullmatch(
        r"(?:发布单位[：:])?([\u4e00-\u9fff]{3,35}(?:指挥部|人民政府办公室|人民政府|委员会|管理局|办公室|厅|局))(?:（代章）)?", compact(r[2])))), "")
    evidence = cover[:10]
    date_pattern = r"(\d{4})年(\d{1,2})月(\d{1,2})日"
    issued = next((m for r in cover[:14] if (m := re.fullmatch(date_pattern, re.sub(r"\s", "", r[2])))), None)
    effective, warning = "", ""
    for i, row in enumerate(lines):
        if not re.search("本预案自|生效时间|实施时间", compact(row[2])):
            continue
        clause = re.sub(r"\s", "", "".join(r[2] for r in lines[i:i+3]))
        explicit = re.search(r"(?:本预案自|生效时间[：:]|实施时间[：:])" + date_pattern + r"(?:起)?(?:施行|实施|生效)?", clause)
        by_issue = re.search("本预案自(?:印发|发布|公布)之?日起(?:施行|实施|生效)", clause)
        if not explicit and not by_issue:
            continue
        evidence = cover[:10] + lines[i:i+3]
        found = explicit or issued
        if found:
            if not explicit and number and "〔" + found[1] + "〕" not in number:
                warning = "落款日期与文号年份冲突，生效时间待核"
            else:
                try:
                    effective = date(*map(int, found.groups())).isoformat()
                except ValueError:
                    warning = "日期无效，待核"
        break
    for key, label, value in (("planName", "预案名称", name), ("planLevel", "预案等级", level),
                              ("effectiveDate", "生效时间", effective), ("publisher", "发布单位", pub)):
        result[key] = value
        items.append(dict(id="metadata-" + key, level="", topic="metadata", label=label,
                          value=value or None, section="封面与实施条款", group="", important=False,
                          review=("据标题识别，行政层级及权限待核" if key == "planLevel" and not scope
                                  and (kind == "html" or not name.startswith(("四川省", "阿坝州", "阿坝藏族羌族自治州"))) else "")
                          if value else (warning if key == "effectiveDate" and warning else "原文未明确，待核"),
                          sources=source_refs(evidence if key == "effectiveDate" else cover[:12])))
    return result


def run(path, kind, name, *, pages=None):
    if pages is None:
        pages = read_document(Path(path), kind)
    if not any(any(c.isalpha() for c in line) for _, lines, _, _ in pages for line in lines):
        raise ValueError("没有读取到正文文字，请上传文字版预案")
    hazard, levels, items, issues = extract(name, pages)
    text = " ".join("".join(lines) for _, lines, _, _ in pages[:4])
    number = re.search(r"[^\s。；，]{1,20}〔\d{4}〕\s*\d+\s*号", name if kind == "html" else text)
    result = dict(schemaVersion=1, ruleVersion=RULE_VERSION, hazard=hazard,
                  metadata=metadata(pages, kind, number[0] if number else "", items, name),
                  documentNumber=number[0] if number else "", levels=levels, items=items, issues=issues)
    if kind == "docx":
        result["metadata"]["pageCount"] = saved_page_count(path)
    result["workflowNodes"] = native_nodes(result)
    data = json.dumps(result, ensure_ascii=False)
    if len(data.encode()) > 12 * 1024 * 1024:
        raise ValueError("拆解结果超过处理上限，请拆分原件")
    return data

if __name__ == "__main__":
    try:
        data = run(*sys.argv[1:])
    except FileNotFoundError:
        data = json.dumps({"error": "本机缺少该格式所需的离线解析组件"}, ensure_ascii=False)
    except TimeoutExpired:
        data = json.dumps({"error": "文件读取超时，请检查原件后重试"}, ensure_ascii=False)
    except (CalledProcessError, ParseError, BadZipFile, KeyError, OSError):
        data = json.dumps({"error": "无法读取文件，原件可能损坏、加密或使用了不支持的格式"}, ensure_ascii=False)
    except ValueError as ex:
        detail = str(ex)
        data = json.dumps({"error": detail if detail and "\u4e00" <= detail[0] <= "\u9fff" else "无法读取文件，请检查原件"}, ensure_ascii=False)
    sys.stdout.buffer.write(data.encode("utf-8"))
