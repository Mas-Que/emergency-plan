"""Offline schema 1 business-package validation for the plan management service."""
import json
import re
import sys
from decimal import Decimal
from graphlib import CycleError, TopologicalSorter
from hashlib import sha256
from pathlib import Path
from subprocess import SubprocessError
from unicodedata import normalize
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from operator import eq, ge, gt, le, lt

# Shared with the installed skill. Both use this file for validation and frontend projection.
# The service is deployed offline and must never import or execute user-installed skills.
LEVEL_RECORDS = ("start", "command", "dispatch", "termination")
SHA256 = re.compile(r"[0-9a-fA-F]{64}")
SCHEMA_VERSION = 1
IDENTIFIER = re.compile(r"[a-zA-Z][a-zA-Z0-9_.-]{0,63}")
OPERATORS = {"eq": eq, "gt": gt, "ge": ge, "lt": lt, "le": le}
PHASES = ("before_response", "any_time", "active_response", "recovery")
ACTIVATIONS = ("listed", "required", "conditional")
STATUS = ("verified", "conflict", "pending")
LEVEL_NUMBERS = {
    **{name + "级": number for number, name in enumerate("一二三四五", 1)},
    **{name + "级": number for number, name in enumerate("ⅠⅡⅢⅣⅤ", 1)},
    **{name + "级": number for number, name in enumerate("12345", 1)},
    **{name + "级": number for number, name in enumerate(("I", "II", "III", "IV", "V"), 1)},
}


def ensure(condition, message):
    if not condition:
        raise ValueError(message)


def text(value):
    return isinstance(value, str) and bool(value.strip())


def identifier(value):
    return isinstance(value, str) and bool(IDENTIFIER.fullmatch(value))


def sha256_value(value):
    return isinstance(value, str) and bool(SHA256.fullmatch(value))


def records(value, label):
    ensure(isinstance(value, list) and all(isinstance(item, dict) for item in value), f"{label} 须为对象数组")
    return value


def keyed(values, key, label):
    result = {}
    for item in records(values, label):
        value = item.get(key)
        valid = type(value) is int and value > 0 if key == "source_index" else identifier(value)
        ensure(valid, f"{label} 的 {key} 缺失或格式错误")
        ensure(value not in result, f"{label} 的 {key} 重复：{value}")
        result[value] = item
    return result


def number(value):
    if type(value) not in (int, float, Decimal):
        return None
    result = Decimal(str(value))
    return result if result.is_finite() else None


def field_definitions(values):
    fields = keyed(values, "id", "fields")
    for key, field in fields.items():
        kind = field.get("type")
        ensure(kind in ("number", "boolean", "enum", "text"), f"{key} 的字段类型未知")
        if kind == "enum":
            values = field.get("values")
            ensure(isinstance(values, list) and values and all(text(v) for v in values), f"{key} 须声明枚举值")
            ensure(len(set(values)) == len(values), f"{key} 的枚举值重复")
        if kind == "number":
            ensure(text(field.get("unit")), f"{key} 须声明度量单位，无单位时填“无量纲”")
            ensure(type(field.get("integer", False)) is bool, f"{key}.integer 须为布尔值")
            for limit in ("minimum", "maximum"):
                ensure(limit not in field or number(field[limit]) is not None, f"{key}.{limit} 须为有限数字")
            if "minimum" in field and "maximum" in field:
                ensure(number(field["minimum"]) <= number(field["maximum"]), f"{key} 的最大值小于最小值")
    return fields


def typed_value(field, value, *, input_value=False):
    kind = field["type"]
    if kind == "number":
        converted = number(value)
        ensure(converted is not None, f"{field['id']} 须为数字，单位 {field['unit']}")
        if input_value:
            if field.get("integer"):
                ensure(converted == converted.to_integral_value(), f"{field['id']} 须为整数")
            for bound, compare in (("minimum", ge), ("maximum", le)):
                if bound in field:
                    ensure(compare(converted, number(field[bound])), f"{field['id']} 超出 {bound} {field[bound]}")
        return converted
    if kind == "boolean":
        ensure(type(value) is bool, f"{field['id']} 须为布尔值")
    else:
        ensure(text(value), f"{field['id']} 须为文本")
        if kind == "enum":
            ensure(value in field["values"], f"{field['id']} 不在允许的枚举值内")
    return value


def validate_expression(value, fields):
    ensure(isinstance(value, dict), "表达式须为对象")
    keys = set(value)
    if keys in ({"all"}, {"any"}):
        children = next(iter(value.values()))
        ensure(isinstance(children, list) and children, "any/all 须至少包含一项")
        for child in children:
            validate_expression(child, fields)
    elif keys == {"manual"}:
        ensure(text(value["manual"]), "人工判断须说明依据或原因")
    else:
        ensure(keys == {"field", "op", "value"}, "条件须为 all、any、manual 或 field/op/value")
        field_id, op = value["field"], value["op"]
        ensure(identifier(field_id) and field_id in fields, f"条件引用未知字段：{field_id}")
        ensure(isinstance(op, str) and op in OPERATORS, f"未知比较运算：{op}")
        field = fields[field_id]
        ensure(op == "eq" or field["type"] == "number", f"{op} 只用于数值字段")
        typed_value(field, value["value"])


def has_manual(expression):
    return "manual" in expression or any(
        has_manual(child) for key in ("all", "any") for child in expression.get(key, [])
    )


def can_match_without_manual(expression):
    if "manual" in expression:
        return False
    for op, combine in (("any", any), ("all", all)):
        if op in expression:
            return combine(can_match_without_manual(child) for child in expression[op])
    return True


def valid_source(record):
    return isinstance(record, dict) and text(record.get("text")) and text(record.get("cite"))


def predecessors(item):
    return item.get("depends_on", item["source"].get("depends_on", []))


def validate_scope(scope, levels, label):
    if scope is None:
        return
    ensure(records(scope, f"{label}.scope"), f"{label}.scope 不能为空")
    for window in scope:
        numbers = window.get("levels", list(levels))
        ensure(isinstance(numbers, list) and (numbers or (not levels and "levels" not in window)) and all(type(n) is int and n in levels for n in numbers),
               f"{label}.scope 引用未声明等级")
        ensure(len(numbers) == len(set(numbers)), f"{label}.scope 等级重复")
        ensure("phase" not in window or window["phase"] in PHASES, f"{label}.scope 阶段无效")
        ensure("activation" not in window or window["activation"] in ACTIVATIONS, f"{label}.scope 组建类型无效")
        ensure(text(window.get("note")), f"{label}.scope 须注明适用范围的来源依据")


def level_numbers(source):
    if source.get("response_structure") != "named":
        return LEVEL_NUMBERS
    names = source.get("expected_levels")
    ensure(isinstance(names, list) and names and all(text(v) for v in names)
           and len(set(names)) == len(names) and all(n not in LEVEL_NUMBERS for n in names),
           "自定义响应级别须按原文登记不重复的非数字名称")
    return {name: i for i, name in enumerate(names, 1)}


def validate_package(package):
    ensure(isinstance(package, dict) and type(package.get("schema_version")) is int
           and package["schema_version"] == SCHEMA_VERSION, "不支持的业务配置版本")
    ensure(identifier(package.get("version_id")) and text(package.get("hazard")), "version_id 或 hazard 无效")
    revision = package.get("revision")
    ensure(type(revision) is int and 0 < revision < 2**63, "revision 须为正整数")
    source = package.get("source")
    ensure(package.get("enabled", False) is False and isinstance(source, dict) and source.get("enabled") is False
           and source.get("source_status") in STATUS and sha256_value(source.get("sha256"))
           and text(source.get("doc_no")) and text(source.get("source"))
           and sha256_value(package.get("extraction_sha256")), "来源、指纹或未启用状态无效")
    ensure(isinstance(source.get("issues", []), list) and all(text(s) for s in source.get("issues", [])),
           "原件待核说明须为文字列表")
    fields = field_definitions(package.get("fields"))
    if "event_scope" in package:
        scope = package["event_scope"]
        ensure(isinstance(scope, dict)
               and all(text(scope.get(key)) for key in ("cite", "out_of_scope_note", "pending_note")),
               "事件适用范围须注明出处、范围外与待核处理")
        validate_expression(scope.get("expression"), fields)
        ensure(not has_manual(scope["expression"]), "事件适用范围须使用已核定的结构化输入")
    level_rows = records(package.get("levels"), "levels")
    names = level_numbers(source)
    ensure(source.get("response_structure", "graded") in ("graded", "ungraded", "named"), "响应结构未知")
    if source.get("expected_levels") is not None:
        ensure(source["expected_levels"] == [row.get("name") for row in level_rows], "业务包等级与原件登记不一致")
    ungraded = source.get("response_structure") == "ungraded"
    ensure(bool(level_rows) != ungraded, "分级预案须包含实际等级，无分级须明确登记且不得虚构等级")
    if ungraded:
        ensure(valid_source(source.get("ungraded_basis")), "无分级须注明原文依据")
    numbers = set()
    ids = set()
    for level in level_rows:
        num = level.get("level")
        ensure(type(num) is int and num in names.values() and num not in numbers, "响应等级编号无效或重复")
        numbers.add(num)
        ensure(names.get(level.get("name")) == num and level.get("match") in ("any", "all"), f"{num} 级名称或组合方式无效")
        details = level.get("details")
        ensure(isinstance(details, dict) and all(valid_source(details.get(key)) for key in LEVEL_RECORDS),
               f"{num} 级缺少启动、指挥、调度或终止依据")
        criteria = keyed(level.get("criteria"), "source_index", f"{num} 级判据")
        ensure(criteria and list(criteria) == list(range(1, len(criteria) + 1)), f"{num} 级判据须按原条次从 1 连续排列")
        for rule in criteria.values():
            rule_id = rule.get("id")
            ensure(identifier(rule_id) and rule_id not in ids, f"判据 ID 缺失或重复：{rule_id}")
            ids.add(rule_id)
            ensure(valid_source(rule.get("source")), f"{rule_id} 缺少原条款依据")
            validate_expression(rule.get("expression"), fields)
            if rule["source"].get("status") in ("conflict", "pending", "待核", "存在冲突"):
                ensure(has_manual(rule["expression"]), f"{rule_id} 的原文待核项须保留人工判断")
                if can_match_without_manual(rule["expression"]):
                    ensure(valid_source(rule.get("verified_partial")),
                           f"{rule_id} 的待核条款存在自动命中分支，须登记已核清部分及依据")
    for collection in ("groups", "steps", "member_duties"):
        items = keyed(package.get(collection), "id", collection)
        for key, item in items.items():
            source = item.get("source")
            ensure(valid_source(source), f"{key} 缺少原条款依据")
            validate_scope(item.get("scope"), numbers, key)
            if collection == "steps":
                ensure(source.get("mode") in ("gate", "parallel", "conditional", "immediate")
                       and all(text(source.get(k)) for k in ("trigger", "owner", "output")), f"{key} 缺少步骤执行信息")
                before = predecessors(item)
                ensure(isinstance(before, list) and all(identifier(ref) and ref in items for ref in before),
                       f"{key} 引用未知前置步骤")
                ensure(len(before) == len(set(before)), f"{key} 重复引用前置步骤")
                if "depends_on" in item:
                    ensure(text(item.get("dependency_note")) and set(source.get("depends_on", [])) <= set(before),
                           f"{key} 补充前置步骤须附来源且保留草案已有依赖")
            elif collection == "groups":
                ensure(text(source.get("name")) and text(source.get("lead"))
                       and isinstance(source.get("members"), list) and all(text(unit) for unit in source["members"]),
                       f"{key} 缺少工作组及成员信息")
            else:
                ensure(text(source.get("unit")), f"{key} 缺少责任单位")
        if collection == "steps":
            try:
                tuple(TopologicalSorter({key: predecessors(item) for key, item in items.items()}).static_order())
            except CycleError:
                raise ValueError("流程前置步骤存在循环") from None
    return numbers, fields


def compact(value):
    return re.sub(r"\s+", "", normalize("NFKC", value))


def source_pages(path, kind, doc_text):
    from documents import read_document
    if kind == "doc":
        ensure(doc_text, "旧版 Word 缺少正文，无法核实引文")
        return {(1, 1): compact(Path(doc_text).read_text(encoding="utf-8"))}
    ensure(kind in ("pdf", "ofd", "docx"), "不支持的预案格式")
    pages = {}
    for i, (location, rows, _, _) in enumerate(read_document(path, kind), 1):
        key = tuple(map(int, re.findall(r"\d+", location))) if kind == "ofd" else (1, i)
        pages[key] = compact("".join(rows))
    return pages


def cited_records(data):
    if data["source"].get("response_structure") == "ungraded":
        yield data["source"]["ungraded_basis"]
    for level in data["levels"]:
        yield from (level["details"][k] for k in LEVEL_RECORDS)
        for rule in level["criteria"]:
            yield rule["source"]
    for key in ("groups", "steps", "member_duties"):
        for item in data[key]:
            yield item["source"]


def paragraph_only(record):
    return (all("paragraph" in ref for ref in record["evidence"])
            and all(paragraph_only(child) for key in ("linked_criteria", "unit_duties")
                    for child in record.get(key, [])))


def check_evidence(record, pages, word):
    ensure(valid_source(record), "缺少条款正文或出处")
    cite = record["cite"]
    ensure(all(isinstance(record.get(k, ""), str) for k in ("review_note", "review_reason", "status")),
           f"条款待核信息格式错误，请核对 {cite}")
    evidence = records(record.get("evidence"), "原文引文")
    ensure(evidence, f"缺少原文引文，请核对 {cite}")
    for part in evidence:
        doc, page, quote = part.get("doc", 1), part.get("page"), part.get("quote")
        if "paragraph" in part:
            n = part["paragraph"]
            ensure(word and "page" not in part and type(doc) is int and doc == 1 and type(n) is int and n > 0 and text(quote)
                   and (1, n) in pages and compact(quote) in pages[1, n], f"引文与原段落不符，请核对 {cite}")
            continue
        ensure(type(doc) is int and doc > 0 and type(page) is int and page > 0 and text(quote),
               f"引文页码或内容无效，请核对 {cite}")
        body = "".join(pages.values()) if word else pages.get((doc, page), "")
        ensure(compact(quote) in body, f"引文与原件不符，请核对 {cite}")
    for key in ("linked_criteria", "unit_duties"):
        for child in records(record.get(key, []), key):
            check_evidence(child, pages, word)


def evidence_view(record):
    result = []
    for part in record.get("evidence", []):
        clean = {k: part[k] for k in ("doc", "page", "paragraph", "quote") if k in part}
        if "paragraph" in clean:
            clean["location"] = f"第 {clean['paragraph']} 段"
        elif clean.get("doc", 1) != 1:
            clean["location"] = f"文档 {clean['doc']} 第 {clean['page']} 页"
        result.append(clean)
    return result


def public_scope(item):
    return [{k: w[k] for k in ("phase", "levels", "activation", "note") if k in w}
            for w in item.get("scope") or []]


def clause_view(record, word):
    result = dict(text=record["text"], cite=record["cite"], evidence=evidence_view(record))
    for name in ("name", "unit", "activation", "lead", "branch", "parent"):
        if text(record.get(name)):
            result[name] = record[name]
    if isinstance(record.get("members"), list) and all(text(v) for v in record["members"]):
        result["members"] = record["members"]
    notes = [record[key] for key in ("review_note", "review_reason") if text(record.get(key))]
    if record.get("status", "verified") not in ("verified", "confirmed", "已核") and not notes:
        notes.append("条款待核")
    if word and any("page" in part for part in result["evidence"]):
        notes.append("Word 仅核正文，页码待核")
    result["review"] = "；".join(notes)
    if record.get("linked_criteria"):
        result["linkedCriteria"] = [clause_view(c, word) for c in record["linked_criteria"]]
        result["match"] = record.get("match") if record.get("match") in ("any", "all") else None
    return result


def plan_view(data, word):
    def scoped(item):
        return dict(id=item["id"], scope=public_scope(item), **clause_view(item["source"], word))

    def criterion(rule):
        row = clause_view(rule["source"], word)
        if has_manual(rule["expression"]):
            row["review"] = "；".join(filter(None, [row["review"], "含须由业务人员判断的条件"]))
        return dict(id=rule["id"], **row)

    source = data["source"]
    duties = [scoped(i) for i in data["member_duties"]]
    for group in data["groups"]:
        for index, duty in enumerate(group["source"].get("unit_duties", []), 1):
            ensure(text(duty.get("unit")), "组内专责须注明责任单位")
            if not any(item["source"] == duty and item.get("scope") == group.get("scope")
                       for item in data["member_duties"]):
                row = clause_view(duty, word)
                row["parent"] = group["source"]["name"]
                duties.append(dict(id=f'{group["id"]}:{index}', scope=public_scope(group), **row))
    levels = [dict(level=row["level"], name=row["name"], match=row["match"],
                   criteria=[criterion(c) for c in row["criteria"]],
                   details={k: clause_view(row["details"][k], word) for k in LEVEL_RECORDS})
              for row in data["levels"]]
    return dict(schemaVersion=1, readOnly=True, versionId=data["version_id"], revision=data["revision"],
                responseStructure=source.get("response_structure", "graded"),
                docNo=source["doc_no"], hazard=data["hazard"], sourceStatus=source["source_status"],
                issues=source.get("issues", []), levels=levels, groups=[scoped(i) for i in data["groups"]],
                memberDuties=duties,
                ungradedBasis=clause_view(source["ungraded_basis"], word) if not levels else None)


def workflow_node(item, levels, fields, edges, word):
    key, src, scope = item["id"], item["source"], item.get("scope") or []
    stage, origin = src.get("stage", ""), src.get("origin_level")
    for name in ("title", "stage", "branch", "review_reason", "review_note", "upgrade_review"):
        ensure(name not in src or isinstance(src[name], str), f"流程 {key} 的 {name} 须为文字")
    ensure(stage in ("", "report", "meet", "start", "dispatch", "end", "review"), f"流程 {key} 的展示环节无效")
    ensure(src.get("id", key) == key, f"流程 {key} 与原条标识不一致")
    if "trigger_expression" in src:
        validate_expression(src["trigger_expression"], fields)
    if "timing" in src:
        timing = src["timing"]
        ensure(isinstance(timing, dict) and text(timing.get("literal"))
               and all(text(timing[k]) for k in ("anchor", "frequency", "unit") if k in timing),
               f"流程 {key} 的时限格式无效")
        if "value" in timing:
            ensure(number(timing["value"]) is not None and timing["value"] >= 0 and text(timing.get("unit"))
                   and text(timing.get("anchor")), f"流程 {key} 缺少时限数值、起算点或单位")
    for name in ("participants", "recipients"):
        ensure(isinstance(src.get(name, []), list) and all(text(v) for v in src.get(name, [])),
               f"流程 {key} 的参与或接收单位须为文字数组")
    ensure("location" not in src or text(src["location"]), f"流程 {key} 的地点须为文字")
    reasons = []
    if not text(src.get("title")) or not stage:
        reasons.append("请补充流程标题或展示环节")
    if not scope or any("phase" not in w for w in scope):
        reasons.append("适用时段待核")
    if word and any("page" in e for e in src.get("evidence", [])):
        reasons.append("Word 正文引文已匹配，页码需人工核对")
    if origin is not None:
        ensure(type(origin) is int and origin in levels, f"流程 {key} 的来源等级无效")
        for w in scope:
            for target in w.get("levels", levels):
                while target != origin:
                    edge = edges.get(str(target))
                    ensure(stage not in ("start", "end") and "levels" in w and edge
                           and edge["base"] <= origin and edge["evidence"] in src["evidence"],
                           f"流程 {key} 跨级适用缺少继承依据或涉及启动、终止权限")
                    target = edge["base"]
    reason = src.get("review_reason") or src.get("review_note")
    if reason:
        reasons.append(reason)
    elif src.get("status", "verified") not in ("verified", "confirmed", "已核"):
        reasons.append("原文条款待核")
    return dict(id=key, title=src.get("title") or "", stage=stage, mode=src["mode"],
                trigger=src["trigger"], owner=src["owner"], text=src["text"], output=src["output"],
                cite=src["cite"], evidence=evidence_view(src), scope=public_scope(item), branch=src.get("branch", ""),
                participants=src.get("participants", []), recipients=src.get("recipients", []),
                location=src.get("location", ""),
                originLevel=origin, dependsOn=predecessors(item), review="；".join(reasons),
                upgradeReview=src.get("upgrade_review", ""),
                timing={k: v for k, v in src.get("timing", {}).items() if k in ("literal", "anchor", "value", "unit", "frequency")},
                triggerExpression=src.get("trigger_expression"), dispatchAllowed=False)


def unique_object(pairs):
    result = dict(pairs)
    ensure(len(result) == len(pairs), "业务包中存在重复字段")
    return result


def run(path, package, kind, doc_text=None):
    path, package = Path(path), Path(package)
    ensure(package.stat().st_size <= 9 * 1024 * 1024, "业务包超过 9 MB")
    data = json.loads(package.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_object)
    ensure(isinstance(data, dict) and not data.get("preview_only") and not data.get("sample_only"),
           "请选择完整的未启用业务包，不能导入预览或样例")
    levels, fields = validate_package(data)
    source = data["source"]
    ensure(sha256(path.read_bytes()).hexdigest() == source["sha256"].lower(), "业务包与当前预案原件指纹不一致")
    ensure(data["steps"], "业务包没有工作流程")
    word = kind in ("doc", "docx")
    pages = source_pages(path, kind, doc_text)
    if not word:
        for name in ("page_count", "physical_pages"):
            ensure(name not in source or source[name] == len(pages), "原件页数与业务包登记不一致")
    for record in cited_records(data):
        check_evidence(record, pages, word)
    edges = source.get("inheritance", {})
    ensure(isinstance(edges, dict), "措施继承格式错误")
    for target, edge in edges.items():
        ensure(target in {str(n) for n in levels} and isinstance(edge, dict)
               and type(edge.get("base")) is int and edge["base"] in levels and edge["base"] > int(target),
               "措施继承等级无效")
        check_evidence(dict(text="措施继承", cite=edge.get("cite"), evidence=[edge.get("evidence")]), pages, word)
    nodes = [workflow_node(i, levels, fields, edges, word) for i in data["steps"]]
    info = dict(versionId=data["version_id"], revision=data["revision"], hazard=data["hazard"],
                docNo=source["doc_no"], sourceStatus=source["source_status"], sourceSha256=source["sha256"],
                levels=sorted(levels), pendingCount=sum(bool(n["review"]) for n in nodes),
                evidenceMode=("paragraph" if kind == "docx" and all(
                    paragraph_only(rec) for rec in cited_records(data)
                ) and all("paragraph" in edge["evidence"] for edge in edges.values()) else "body") if word else "page")
    return dict(skill=info, workflowNodes=nodes, skillPackage=data, planView=plan_view(data, word))


if __name__ == "__main__":
    try:
        output = json.dumps(run(*sys.argv[1:]), ensure_ascii=False, allow_nan=False).encode("utf-8")
        ensure(len(output) <= 12 * 1024 * 1024, "导入结果超过处理上限")
    except ValueError as exc:
        message = str(exc)
        output = json.dumps({"error": message[:200] if re.search("[一-龥]", message) else "业务包格式无效，请核对 JSON 文件"}).encode()
    except (TypeError, KeyError, AttributeError, RecursionError, OSError, BadZipFile, ParseError, SubprocessError):
        output = json.dumps({"error": "业务包结构不完整或无法核对原件，请检查文件及离线解析环境"}).encode()
    sys.stdout.buffer.write(output)
