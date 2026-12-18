#!/usr/bin/env python3
"""Export validated emergency-plan review data to an editable Excel workbook."""

import argparse
import json
import math
import re
from collections import defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile
from unicodedata import east_asian_width

from check_plan import require_distinct_output, validate

try:
    from openpyxl import Workbook
    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.hyperlink import Hyperlink
except ImportError as exc:
    raise SystemExit('生成 Excel 需 openpyxl 3.1 或以上。运行 python3 -m pip install "openpyxl>=3.1"。') from exc


FONT = "Helvetica Neue"
GREEN = "174B3C"
INK = "233B33"
RED = "FFA33C34"
WRAP = Alignment(wrap_text=True, vertical="top")
BODY = Font(name=FONT, size=10, color=INK)
LABEL = Font(name=FONT, size=10, color=GREEN, bold=True)
LINK = Font(name=FONT, size=10, color=GREEN, underline="single")
EMPHASIS = InlineFont(rFont=FONT, sz=10, color=RED, b=True)
ROW_RULE = Border(bottom=Side(style="thin", color="DCE6DF"))
TITLE_RULE = Border(bottom=Side(style="thin", color="B5CABE"))
HEADER_ROW = 5
KEY_TEXT = re.compile(
    r"受灾面积|受害面积|死亡人数|重伤人数|失踪人数|转移人数|降水量|警戒水位|保证水位|"
    r"(?:[≥≤<>＝=]\s*)?\d[\d,]*(?:\.\d+)?(?:\s*[—–－~～至-]\s*\d[\d,]*(?:\.\d+)?)?"
    r"\s*(?:万人|人|公顷|公里|千米|毫米|小时|分钟|天|级|mm|%|％|米|年一遇)(?:以内|以上|以下|以外|内)?|"
    r"决定启动|宣布启动|报请|批准|签发|终止响应|立即报告|立即报送|立即转移|应组建|按需|视情|待核|存在冲突"
)
MATCH = {"any": "符合任一项", "all": "须同时满足"}
STATUS = {"verified": "已核对", "conflict": "存在冲突", "pending": "待核"}
MODE = {"gate": "阶段确认", "parallel": "并行", "conditional": "条件触发", "immediate": "立即办理"}
LEVEL_FIELDS = {"start": "启动决定与通知", "command": "指挥体系及前指", "dispatch": "力量调度", "termination": "调整、终止与恢复"}
PLAN_FIELDS = {
    "title": "预案全称", "doc_no": "文号", "source": "来源原件", "sha256": "原件 SHA-256",
    "physical_pages": "物理页数", "page_count": "页数", "source_format": "原件格式",
    "source_status": "来源状态", "enabled": "数据所列启用状态", "expected_levels": "原件所列响应等级",
    "issued_on": "发文日期", "cover_date": "封面日期", "print_date": "印发日期", "effective_on": "实施日期",
    "effective_rule": "生效说明", "authority": "发布机关", "disclosure": "公开属性",
    "replaces": "替代预案", "supersedes": "替代预案", "release_evidence": "发布授权登记",
}


def display(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, list):
        return "、".join(display(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def numbered(items):
    return "\n".join(f"{index}、{item}" for index, item in enumerate(items, 1))


def points(value):
    parts = [part.strip() for part in re.split(r"(?<=[。；])|\n+", value) if part.strip()]
    return numbered(parts) if len(parts) > 1 else value


def condition_text(level):
    items = []
    for record in level["conditions"]:
        branch = record.get("branch", "")
        text = record["text"]
        if branch and branch not in text[:len(branch) + 2]:
            text = f"【{branch}】{text}"
        if record.get("match") in MATCH:
            text = f"【{MATCH[record['match']]}】{text}"
        if record.get("status") in ("conflict", "pending", "unresolved", "待核", "存在冲突"):
            text += "【待核】"
        elif record.get("review_note"):
            text += "【有复核说明】"
        items.append(text)
    summary = numbered(items)
    return "\n".join(filter(None, (MATCH.get(level.get("match")), summary)))


def set_text(cell, text, highlight=False):
    if len(text) > 32767:
        raise ValueError(f"{cell.parent.title} {cell.coordinate} 超出 Excel 单元格字符上限。")
    matches = list(KEY_TEXT.finditer(text)) if highlight else []
    if not matches:
        cell.value = text
        # Original excerpts and identifiers are literal text, including a leading '='.
        cell.data_type = "s"
        return
    pieces = []
    offset = 0
    for match in matches:
        if match.start() > offset:
            pieces.append(text[offset:match.start()])
        pieces.append(TextBlock(EMPHASIS, match.group()))
        offset = match.end()
    if offset < len(text):
        pieces.append(text[offset:])
    cell.value = CellRichText(pieces)


def write_row(sheet, index, values, widths, *, key_columns=(), section=False):
    lines = 1
    fill_color = "DCE9DF" if section else ("F4F8F4" if index % 2 == 0 else "FFFFFF")
    fill = PatternFill("solid", fgColor=fill_color)
    for column, (value, width) in enumerate(zip(values, widths), 2):
        cell = sheet.cell(index, column)
        text = display(value)
        set_text(cell, text, column in key_columns)
        cell.font = LABEL if column == 2 or section else BODY
        cell.fill = fill
        cell.alignment = WRAP
        cell.border = ROW_RULE
        wrapped = 0
        for line in text.split("\n"):
            units = sum(2 if east_asian_width(char) in "WFA" else 1 for char in line)
            wrapped += max(1, math.ceil(units / max(1, width - 3)))
        lines = max(lines, wrapped)
    sheet.row_dimensions[index].height = min(409, max(19, 13 * lines + 7))


def create_sheet(workbook, name, title, doc_no, headings, widths):
    sheet = workbook.create_sheet(name)
    sheet.sheet_view.showGridLines = False
    sheet.freeze_panes = "C6"
    sheet.column_dimensions["A"].width = 2.83
    set_text(sheet["B2"], title)
    sheet["B2"].font = Font(name=FONT, size=14, color=GREEN, bold=True)
    sheet.row_dimensions[2].height = 23
    set_text(sheet["B3"], sheet.title)
    set_text(sheet["C3"], doc_no)
    for cell in (sheet["B3"], sheet["C3"]):
        cell.font = Font(name=FONT, size=10, color="51695C", italic=True)
    for column, (heading, width) in enumerate(zip(headings, widths), 2):
        sheet.cell(2, column).border = TITLE_RULE
        header = sheet.cell(HEADER_ROW, column, heading)
        header.font = Font(name=FONT, size=10, color="FFFFFF", bold=True)
        header.fill = PatternFill("solid", fgColor=GREEN)
        header.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        sheet.column_dimensions[get_column_letter(column)].width = width
    sheet.row_dimensions[HEADER_ROW].height = 24
    sheet.print_title_rows = "1:5"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    return sheet


def set_filter(sheet, widths):
    if sheet.max_row > HEADER_ROW:
        sheet.auto_filter.ref = f"B{HEADER_ROW}:{get_column_letter(len(widths) + 1)}{sheet.max_row}"


def add_link(cell, sheet):
    target = sheet.title.replace("'", "''")
    cell.hyperlink = Hyperlink(ref=cell.coordinate, location=f"'{target}'!B5")
    cell.font = LINK


def group_rows(data):
    for group in data["groups"]:
        prefix = [group["name"], group.get("parent"), group["activation"]]
        explicit = group.get("unit_duties", {})
        duties = defaultdict(list)
        if isinstance(explicit, dict):
            for unit, text in explicit.items():
                duties[unit].append((text, group["cite"]))
        else:
            for duty in explicit:
                if isinstance(duty, dict):
                    duties[duty["unit"]].append((duty["text"], duty["cite"]))
                else:
                    duties[""].append((duty, group["cite"]))

        roster = [(group["lead"], "牵头／组建", points(group["text"]))]
        roster.extend((member, "参加单位或人员", "") for member in group["members"])
        known = {row[0] for row in roster}
        roster.extend((unit, "预案另列分工", "") for unit in duties if unit not in known)
        for unit, role, common in roster:
            entries = duties.get(unit, [])
            tasks = "\n".join(text for text, _ in entries)
            cites = "\n".join(dict.fromkeys([group["cite"], *(cite for _, cite in entries)]))
            yield (*prefix, role, unit, common, tasks, cites)
    for member in data.get("member_duties", []):
        yield ("预案成员单位职责", "", "", "成员单位", member["unit"], "", points(member["text"]), member["cite"])


def evidence_rows(record, scope, item, plan):
    identifier = record.get("id")
    label = f"{item}〔{identifier}〕" if identifier and identifier != item else item
    for excerpt in record.get("evidence") or [{}]:
        doc = excerpt.get("doc", 1) if excerpt else plan["doc_no"]
        yield (
            scope, label, record.get("cite"), doc, excerpt.get("page"),
            excerpt.get("quote"), record.get("branch"), record.get("category"), MATCH.get(record.get("match")),
            STATUS.get(record.get("status"), record.get("status")), record.get("review_note"), record.get("text"),
        )
    for index, child in enumerate(record.get("linked_criteria", []), 1):
        yield from evidence_rows(child, scope, f"{item}.{index}", plan)


def all_evidence(data):
    plan = data["plan"]
    for key, value in plan.items():
        if key != "issues":
            if key == "source_status":
                value = STATUS.get(value, value)
            yield ("版本核查", PLAN_FIELDS.get(key, key), "", plan["doc_no"], "", "", "", "", "", "", "", value)
    for index, issue in enumerate(plan["issues"], 1):
        yield ("版本待核", f"待核事项 {index}", "", plan["doc_no"], "", "", "", "", "", "待核", issue, "")
    for level in data["levels"]:
        for index, condition in enumerate(level["conditions"], 1):
            yield from evidence_rows(condition, level["name"], f"启动判据 {index}", plan)
        for key, label in LEVEL_FIELDS.items():
            yield from evidence_rows(level[key], level["name"], label, plan)
    for group in data["groups"]:
        yield from evidence_rows(group, "工作组", group["name"], plan)
        duties = group.get("unit_duties", {})
        entries = duties.items() if isinstance(duties, dict) else enumerate(duties, 1)
        for unit, duty in entries:
            if isinstance(duty, dict):
                yield from evidence_rows(duty, group["name"], duty.get("unit", unit), plan)
    for index, step in enumerate(data["steps"], 1):
        yield from evidence_rows(step, "处置流程", step.get("id", index), plan)
    for member in data.get("member_duties", []):
        yield from evidence_rows(member, "成员单位职责", member["unit"], plan)


def add_plan(workbook, data):
    plan = data["plan"]
    doc_no = plan["doc_no"]
    title = plan["title"]
    short = title.removeprefix("阿坝州").split("应急预案", 1)[0]
    short = re.sub(r"[\[\]:*?/\\]", "", short).strip(" '")[:18] or "应急预案"

    widths = (13, 88, 44, 46, 23, 33, 23, 38, 43)
    overview = create_sheet(workbook, f"{short}响应总表", title, doc_no, (
        "响应等级", "响应启动条件", "启动决定与通知", "指挥体系及前指", "组织机构", "力量调度",
        "救援处置流程", "调整、终止与恢复", "条款出处及待核",
    ), widths)
    group_widths = (34, 24, 46, 19, 31, 50, 49, 39)
    groups = create_sheet(workbook, f"{short}工作组明细", f"{short}工作组组成与职责", doc_no, (
        "工作组或适用范围", "上级组织", "组建要求", "单位或人员角色", "组成单位及人员", "工作组共同职责",
        "单位单独职责", "条款出处",
    ), group_widths)
    step_widths = (17, 17, 21, 39, 35, 51, 43, 39)
    steps = create_sheet(workbook, f"{short}处置流程", f"{short}救援处置流程", doc_no, (
        "步骤编号", "前置步骤", "办理方式", "触发条件", "责任角色", "办理动作", "完成记录", "条款出处",
    ), step_widths)
    proof_widths = (20, 30, 42, 28, 12, 55, 20, 20, 23, 18, 55, 58)
    evidence = create_sheet(workbook, f"{short}原文与待核", f"{short}原文证据与待核事项", doc_no, (
        "记录范围", "记录名称", "条款出处", "证据文档", "物理页", "原文摘录", "灾种分支", "分类", "判据关系",
        "复核状态", "待核说明", "拆解记录或版本值",
    ), proof_widths)

    for index, level in enumerate(data["levels"], HEADER_ROW + 1):
        cites = "\n".join(dict.fromkeys(level[key]["cite"] for key in LEVEL_FIELDS))
        write_row(overview, index, [
            level["name"], condition_text(level), points(level["start"]["text"]), points(level["command"]["text"]),
            "工作组组成与职责", points(level["dispatch"]["text"]), "救援处置流程明细",
            points(level["termination"]["text"]), f"{cites}\n启动判据出处逐条核对",
        ], widths, key_columns=(3, 4, 5, 7, 9))
        for col, target in ((6, groups), (8, steps), (10, evidence)):
            add_link(overview.cell(index, col), target)
    status = STATUS.get(plan["source_status"], plan["source_status"])
    row = overview.max_row + 2
    write_row(overview, row, ["来源状态", status, "待核事项与原文证据"], widths, section=True)
    add_link(overview.cell(row, 4), evidence)
    for index, issue in enumerate(plan["issues"], 1):
        write_row(overview, row + index, ["待核事项", issue], widths)

    for index, record in enumerate(group_rows(data), HEADER_ROW + 1):
        write_row(groups, index, record, group_widths, key_columns=(4, 7, 8), section=record[3] == "牵头／组建")
    for index, step in enumerate(data["steps"], 1):
        write_row(steps, HEADER_ROW + index, [
            step.get("id", index), step.get("depends_on"), MODE[step["mode"]], step["trigger"], step["owner"],
            points(step["text"]), points(step["output"]), step["cite"],
        ], step_widths, key_columns=(5, 6, 7, 8))
    for index, record in enumerate(all_evidence(data), HEADER_ROW + 1):
        write_row(evidence, index, record, proof_widths, key_columns=(7, 11, 12))
        for column in (5, 6):
            value = record[column - 2]
            if type(value) is int:
                evidence.cell(index, column).value = value
    for sheet, sizes in ((groups, group_widths), (steps, step_widths), (evidence, proof_widths)):
        set_filter(sheet, sizes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Excel 输出路径")
    parser.add_argument("inputs", nargs="+", type=Path, help="一份或多份预案拆解 JSON")
    args = parser.parse_args()
    try:
        if args.output.suffix.lower() != ".xlsx":
            parser.error("输出须为 .xlsx 路径。")
        require_distinct_output(args.output, args.inputs)
        workbook = Workbook()
        workbook.remove(workbook.active)
        for path in args.inputs:
            data = json.loads(path.read_text(encoding="utf-8"))
            errors = validate(data)
            if errors:
                parser.exit(1, f"{path.name} 校验未通过：\n" + "\n".join(errors) + "\n")
            add_plan(workbook, data)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(suffix=".xlsx", dir=args.output.parent, delete=False) as temp:
            temporary_path = Path(temp.name)
        try:
            workbook.save(temporary_path)
            temporary_path.replace(args.output)
        finally:
            temporary_path.unlink(missing_ok=True)
    except (ValueError, OSError) as exc:
        parser.exit(2, f"Excel 导出失败：{exc}\n")
    print(f"已导出 {len(args.inputs)} 份预案至 {args.output}")


if __name__ == "__main__":
    main()
