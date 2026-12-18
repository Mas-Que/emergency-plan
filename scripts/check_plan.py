#!/usr/bin/env python3
"""Validate a draft, check original evidence, and write a Markdown review."""

import argparse
import json
import re
import sys
from pathlib import Path
from subprocess import SubprocessError
from unicodedata import normalize
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

MODES = {"gate": "阶段确认", "parallel": "并行", "conditional": "条件触发", "immediate": "立即办理"}
MATCH = {"any": "任一满足", "all": "全部满足"}
LEVEL_RECORDS = ("start", "command", "dispatch", "termination")
SHA256 = re.compile(r"[0-9a-fA-F]{64}")


def compact(text):
    return re.sub(r"\s+", "", normalize("NFKC", text))


def iter_conditions(conditions):
    for condition in conditions:
        yield condition
        yield from iter_conditions(condition.get("linked_criteria", []))


def iter_records(data):
    if data["plan"].get("response_structure") == "ungraded":
        yield data["plan"]["ungraded_basis"]
    for level in data["levels"]:
        yield from iter_conditions(level["conditions"])
        for key in LEVEL_RECORDS:
            yield level[key]
    yield from data["steps"]
    for group in data["groups"]:
        yield group
        for duty in group.get("unit_duties", []):
            if isinstance(duty, dict):
                yield duty
    yield from data.get("member_duties", [])


def validate(data):
    errors = []

    def fail(where, why):
        errors.append(f"{where}: {why}")

    def obj(value, where):
        if not isinstance(value, dict):
            fail(where, "须为对象")
            return {}
        return value

    def seq(value, where, allow_empty=False):
        if not isinstance(value, list) or (not value and not allow_empty):
            fail(where, "须为数组" if allow_empty else "须为非空数组")
            return []
        return value

    def string(value, where):
        if not isinstance(value, str) or not value.strip():
            fail(where, "须为非空文本")
            return False
        return True

    def texts(value, where, allow_empty=False):
        items = seq(value, where, allow_empty)
        return [item for i, item in enumerate(items, 1) if string(item, f"{where}[{i}]")]

    def record(value, where):
        item = obj(value, where)
        for key in ("text", "cite"):
            string(item.get(key), f"{where}.{key}")
        for key in ("id", "branch", "category", "status", "review_note"):
            if key in item:
                string(item[key], f"{where}.{key}")
        if "match" in item and item["match"] not in ("any", "all"):
            fail(f"{where}.match", "须为 any 或 all")
        if "evidence" in item:
            for i, entry in enumerate(seq(item["evidence"], f"{where}.evidence"), 1):
                location = f"{where}.evidence[{i}]"
                entry = obj(entry, location)
                if "paragraph" in entry and "page" in entry:
                    fail(location, "段落与页码定位请择一使用")
                for key in (("paragraph",) if "paragraph" in entry else ("doc", "page")):
                    number = entry.get(key, 1 if key == "doc" else None)
                    if type(number) is not int or number < 1:
                        fail(f"{location}.{key}", "须为正整数")
                string(entry.get("quote"), f"{location}.quote")
        return item

    def criteria(values, where, ids):
        seen = set()
        for i, value in enumerate(seq(values, where), 1):
            location = f"{where}[{i}]"
            item = record(value, location)
            text, branch = item.get("text"), item.get("branch", "")
            if isinstance(text, str) and isinstance(branch, str):
                key = (compact(text), compact(branch))
                if key in seen:
                    fail(location, "同一分支存在重复判据")
                seen.add(key)
            key = item.get("id")
            if isinstance(key, str):
                if key in ids:
                    fail(f"{location}.id", "同一级的判据 ID 重复")
                ids.add(key)
            if "linked_criteria" in item:
                criteria(item["linked_criteria"], f"{location}.linked_criteria", ids)

    data = obj(data, "root")
    plan = obj(data.get("plan"), "plan")
    for key in ("title", "doc_no", "source"):
        string(plan.get(key), f"plan.{key}")
    status = plan.get("source_status")
    if status not in ("verified", "conflict", "pending"):
        fail("plan.source_status", "须为 verified、conflict 或 pending")
    issues = texts(plan.get("issues"), "plan.issues", allow_empty=True)
    if status in ("conflict", "pending") and not issues:
        fail("plan.issues", "需说明未决的来源问题")
    if plan.get("enabled") is not False:
        fail("plan.enabled", "拆解稿须保持 false，正式启用由有权单位在目标系统办理")
    if "sha256" in plan and not (
        isinstance(plan["sha256"], str) and SHA256.fullmatch(plan["sha256"])
    ):
        fail("plan.sha256", "须为 64 位十六进制 SHA-256")

    names = []
    ungraded = plan.get("response_structure") == "ungraded"
    if ungraded:
        record(plan.get("ungraded_basis"), "plan.ungraded_basis")
        if data.get("levels"):
            fail("levels", "明确无分级时须为空数组")
    for i, entry in enumerate(seq(data.get("levels"), "levels", allow_empty=ungraded), 1):
        where = f"levels[{i}]"
        level = obj(entry, where)
        name = level.get("name")
        if string(name, where + ".name"):
            if name in names:
                fail(where + ".name", "响应等级重复")
            names.append(name)
        if "match" in level and level["match"] not in ("any", "all"):
            fail(f"{where}.match", "须为 any 或 all")
        criteria(level.get("conditions"), f"{where}.conditions", set())
        for key in LEVEL_RECORDS:
            record(level.get(key), where + "." + key)
    if "expected_levels" in plan:
        expected = texts(plan["expected_levels"], "plan.expected_levels", allow_empty=ungraded)
        if names != expected:
            fail("levels", f"须与登记的响应等级及顺序一致：{'、'.join(expected)}")

    dependencies = {}
    for i, entry in enumerate(seq(data.get("steps"), "steps"), 1):
        where = f"steps[{i}]"
        step = record(entry, where)
        for key in ("trigger", "owner", "output"):
            string(step.get(key), where + "." + key)
        if step.get("mode") not in tuple(MODES):
            fail(where + ".mode", "须为 gate、parallel、conditional 或 immediate")
        step_id = step.get("id")
        valid_id = isinstance(step_id, str) and bool(step_id.strip())
        before = texts(step.get("depends_on", []), f"{where}.depends_on", allow_empty=True)
        if before and not valid_id:
            fail(f"{where}.id", "引用前置步骤时须有本步骤 ID")
        if valid_id:
            if step_id in dependencies:
                fail(f"{where}.id", "流程 ID 重复")
            dependencies[step_id] = before
        if len(set(before)) != len(before):
            fail(f"{where}.depends_on", "前置步骤重复")
    missing = False
    for step_id, before in dependencies.items():
        for target in before:
            if target not in dependencies:
                fail(f"steps.{step_id}.depends_on", f"未登记前置步骤 {target}")
                missing = True
    if not missing:
        completed = set()
        while len(completed) < len(dependencies):
            ready = {step for step, before in dependencies.items() if set(before) <= completed}
            if ready == completed:
                fail("steps.depends_on", "流程前置关系存在循环")
                break
            completed = ready

    group_names = set()
    groups = seq(data.get("groups"), "groups", allow_empty=True)
    for i, entry in enumerate(groups, 1):
        where = f"groups[{i}]"
        group = record(entry, where)
        for key in ("name", "activation", "lead"):
            string(group.get(key), f"{where}.{key}")
        texts(group.get("members"), where + ".members")
        unit_duties = group.get("unit_duties", [])
        if isinstance(unit_duties, dict):
            for unit, duty in unit_duties.items():
                string(duty, f"{where}.unit_duties.{unit}")
        else:
            for j, duty in enumerate(seq(unit_duties, f"{where}.unit_duties", allow_empty=True), 1):
                location = f"{where}.unit_duties[{j}]"
                if isinstance(duty, dict):
                    string(record(duty, location).get("unit"), f"{location}.unit")
                else:
                    string(duty, location)
        name = group.get("name")
        if isinstance(name, str):
            if name in group_names:
                fail(where + ".name", "组名重复，请在名称中注明响应或组织范围")
            group_names.add(name)
    if not groups and not issues:
        fail("groups", "若无工作组记录，请在 plan.issues 说明核对边界")
    for i, entry in enumerate(seq(data.get("member_duties", []), "member_duties", allow_empty=True), 1):
        where = f"member_duties[{i}]"
        string(record(entry, where).get("unit"), f"{where}.unit")
    return errors


def md(value):
    return str(value).replace("|", "｜").replace("\n", "<br>")


def details(item):
    labels = {"id": "编号", "branch": "分支", "category": "类别", "status": "状态", "review_note": "复核备注"}
    annotations = [f"{label} {md(item[key])}" for key, label in labels.items() if key in item]
    for ref in item.get("evidence", []):
        place = f"第{ref['paragraph']}段" if "paragraph" in ref else f"D{ref.get('doc', 1)} P{ref['page']}"
        annotations.append(f"原文 {place}「{md(ref['quote'])}」")
    return f"{md(item['text'])}〔{md(item['cite'])}〕" + "".join(f"<br>{text}" for text in annotations)


def condition_lines(items, prefix=""):
    for i, item in enumerate(items, 1):
        number = f"{prefix}{i}"
        yield f"{number}、{details(item)}"
        if "linked_criteria" in item:
            match = MATCH.get(item.get("match"), "子项组合尚未结构化")
            yield f"{number} 子项　{match}"
            yield from condition_lines(item["linked_criteria"], number + ".")


def table(lines, headings, rows):
    lines.append("| " + " | ".join(headings) + " |")
    lines.append("|" + "|".join(["---"] * len(headings)) + "|")
    lines.extend("| " + " | ".join(row) + " |" for row in rows)


def review(data):
    p = data["plan"]
    lines = [f"# {p['title']}", "", f"文号 {p['doc_no']}。来源 {p['source']}。",
             f"来源记录 {p['source_status']}。发布状态 未启用。", ""]
    version_fields = (
        ("sha256", "原件 SHA-256"), ("physical_pages", "原件页数"), ("page_count", "原件页数"),
        ("cover_date", "首页日期"), ("issued_on", "发文日期"), ("print_date", "印发日期"),
        ("effective_on", "生效日期"), ("effective_rule", "生效说明"),
        ("replaces", "替代预案"), ("supersedes", "替代预案"),
    )
    version = [f"- {label}　{md(p[key])}" for key, label in version_fields if p.get(key)]
    if version:
        lines += ["## 版本信息", "", *version, ""]
    if p["issues"]:
        lines += ["## 待核项", "", *(f"- {i}" for i in p["issues"]), ""]
    lines += ["## 响应机制", ""]
    if p.get("response_structure") == "ungraded":
        lines += ["原文明确无分级。", details(p["ungraded_basis"]), ""]
    response_rows = []
    for level in data["levels"]:
        decision = MATCH.get(level.get("match"), "本级判据组合尚未结构化")
        conditions = "<br>".join([decision, *condition_lines(level["conditions"])])
        response_rows.append([md(level["name"]), conditions, *(details(level[key]) for key in LEVEL_RECORDS)])
    if response_rows:
        table(lines, ("响应", "启动判据", "启动决定与报告", "指挥体系", "力量调度", "终止"), response_rows)
    lines += ["", "## 工作组", ""]
    group_rows = []
    for group in data["groups"]:
        info = md("、".join(group["members"])) + "<br>" + details(group)
        duties = group.get("unit_duties", [])
        if isinstance(duties, dict):
            info += "".join(f"<br>{md(unit)}　{md(duty)}" for unit, duty in duties.items())
        else:
            info += "".join(
                f"<br>{md(duty['unit'])}　{details(duty)}" if isinstance(duty, dict) else "<br>" + md(duty)
                for duty in duties
            )
        group_rows.append([md(group["name"]), md(group["activation"]), md(group["lead"]), info])
    table(lines, ("工作组", "启用", "牵头", "组成与职责"), group_rows)
    if data.get("member_duties"):
        lines += ["", "## 成员单位职责", ""]
        table(lines, ("单位", "职责与依据"), ([md(d["unit"]), details(d)] for d in data["member_duties"]))
    lines += ["", "## 工作流程", ""]
    table(lines, ("编号与办理方式", "前置步骤", "触发", "责任", "动作与依据", "完成记录"), (
        [md(" ".join(filter(None, [s.get("id"), MODES[s["mode"]]]))),
         md("、".join(s.get("depends_on", []))), md(s["trigger"]), md(s["owner"]), details(s), md(s["output"])]
        for s in data["steps"]
    ))
    return "\n".join(lines) + "\n"


def require_distinct_output(output, inputs):
    for source in inputs:
        if source and (output.resolve() == source.resolve() or (
            output.exists() and source.exists() and output.samefile(source)
        )):
            raise ValueError("输出路径须与全部输入文件不同。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="拆解 JSON")
    parser.add_argument("--source", type=Path, help="核对指纹、页码或段落与引文的 OFD、PDF、DOCX 原件")
    parser.add_argument("--require-evidence", action="store_true", help="逐条要求可核对的原文引文，允许保留业务待核项")
    parser.add_argument("--coverage", type=Path, help="独立原件核对清单，需同时提供 --source")
    parser.add_argument("--markdown", type=Path, help="可选的对照稿输出路径")
    args = parser.parse_args()
    if args.coverage and not args.source:
        parser.error("--coverage 需与 --source 一起提供")
    if args.require_evidence and not args.source:
        parser.error("--require-evidence 需与 --source 一起提供")
    try:
        if args.markdown:
            require_distinct_output(args.markdown, (args.input, args.source, args.coverage))
        data = json.loads(args.input.read_text(encoding="utf-8"))
        errors = validate(data)
        if not errors and args.source:
            from source_review import check_source

            errors = check_source(data, args.source, args.coverage, require_evidence=args.require_evidence)
        if errors:
            parser.exit(1, "\n".join(errors) + "\n")
        if args.markdown:
            args.markdown.write_text(review(data), encoding="utf-8")
    except (ValueError, OSError, RecursionError, SubprocessError, ParseError, BadZipFile, KeyError) as exc:
        parser.exit(2, f"{exc}\n")
    levels = data["levels"]
    n = sum(len(level["conditions"]) for level in levels)
    nested = sum(1 for level in levels for _ in iter_conditions(level["conditions"])) - n
    checks = "｜仅结构检查"
    if args.source:
        refs = [record.get("evidence", []) for record in iter_records(data)]
        count = sum(len(evidence) for evidence in refs)
        unregistered = refs.count([])
        checks = f"｜已核对原件指纹和可识别页码或段落｜引文核对 {count} 段，{unregistered} 条记录未登记结构化引文"
    if args.coverage:
        checks += "｜独立核对清单已匹配"
    print(f"{data['plan']['doc_no']}｜{len(levels)}级，{n}个启动条目、{nested}个子判据，"
          f"{len(data['groups'])}个组织条目，{len(data['steps'])}个流程节点"
          f"{checks}｜发布未启用")
    return 0


if __name__ == "__main__":
    sys.exit(main())
