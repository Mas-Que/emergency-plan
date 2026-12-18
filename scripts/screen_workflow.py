#!/usr/bin/env python3
"""按原文标注生成大屏工作流程只读预览，不创建响应、拟单或发布记录。"""
import argparse
import json
from pathlib import Path

from business_plan import (MATCH, NO_MATCH, PHASES, ensure, expression_result, field_definitions,
                           keyed, predecessors, read_json, text, typed_value, validate_expression,
                           validate_package, validate_scope)

STAGES = dict(report="事件接报", meet="研判会商", start="启动响应",
              dispatch="指挥调度", end="响应结束", review="复盘总结")
LEVEL = {i: name + "级" for i, name in enumerate("ⅠⅡⅢⅣⅤ", 1)}


def inheritance_path(data, level, origin, evidence):
    path = []
    while origin is not None and level != origin:
        edge = data["source"].get("inheritance", {}).get(str(level))
        ensure(isinstance(edge, dict) and type(edge.get("base")) is int
               and level < edge["base"] <= origin and text(edge.get("cite"))
               and edge.get("evidence") in evidence, f"{level}级缺少直达基础等级的条款或引文")
        path.append(edge)
        level = edge["base"]
    return path


def preview(data, level, phase=None, branches=(), facts=None):
    sample = data.get("sample_only") is True
    if sample:
        ensure(data.get("source", {}).get("enabled") is False, "样本须保持未启用")
        levels = data["sample_levels"]
        ensure(isinstance(levels, list) and all(type(n) is int and n in LEVEL for n in levels), "样本等级错误")
    else:
        validate_package(data)
        levels = [row["level"] for row in data["levels"]]
    labels = LEVEL if sample else {row["level"]: row["name"] for row in data["levels"]}
    ensure((level is None and not levels) or (type(level) is int and level in levels and level in labels), "所选响应等级未登记")
    ensure(phase is None or phase in PHASES, "未知流程时段")
    fields = field_definitions(data.get("fields", []))
    facts = {} if facts is None else facts
    ensure(isinstance(facts, dict) and facts.keys() <= fields.keys(), "事实须为已登记字段组成的对象")
    values = {k: typed_value(fields[k], v, input_value=True) for k, v in facts.items() if v is not None}
    steps = keyed(data["steps"], "id", "steps")
    ensure(set(branches) <= {s["source"].get("branch") for s in steps.values()}, "未知附加分支")
    rows, pending, excluded = [], [], []
    for key, step in steps.items():
        source, scope = step["source"], step.get("scope")
        validate_scope(scope, levels, key)
        windows = [w for w in scope or [] if ("levels" not in w or level in w["levels"])
                   and (phase is None or w.get("phase") in (None, phase, "any_time"))]
        if scope and not windows:
            excluded.append(dict(id=key, reason="等级或时段不适用"))
            continue
        branch = source.get("branch")
        if branch and branch not in branches:
            excluded.append(dict(id=key, reason="未选择分支", branch=branch))
            continue
        stage, evidence = source.get("stage"), source.get("evidence")
        missing = [k for k in ("title", "trigger", "owner", "text", "output", "cite") if not text(source.get(k))]
        if stage not in STAGES:
            missing.append("stage")
        if not windows or any("phase" not in w for w in windows):
            missing.append("scope.phase")
        if not isinstance(evidence, list) or not evidence or not all(
                isinstance(e, dict) and any(type(e.get(k)) is int and e[k] > 0 for k in ("page", "paragraph"))
                and text(e.get("quote")) for e in evidence):
            missing.append("evidence")
        if source.get("mode") not in ("immediate", "conditional", "parallel", "gate"):
            missing.append("mode")
        if missing:
            pending.append(dict(id=key, missing=missing, cite=source.get("cite")))
            continue
        origin = source.get("origin_level")
        ensure(origin is None or (type(origin) is int and origin in levels), f"{key} 原条等级无效")
        inherited = origin is not None and origin != level
        ensure(not inherited or (stage not in ("start", "end") and all("levels" in w for w in windows)),
               f"{key} 不得跨级套用权限或缺少适用等级的措施")
        path = inheritance_path(data, level, origin, evidence)
        reasons = []
        state = "NOT_EVALUATED"
        if "trigger_expression" in source:
            expr = source["trigger_expression"]
            validate_expression(expr, fields)
            state, absent, manual = expression_result(expr, values, fields, {}, key)
            if state == NO_MATCH:
                excluded.append(dict(id=key, reason="触发条件不符"))
                continue
            if state != MATCH:
                reasons.append("待核触发条件 " + "、".join(sorted(absent | manual)))
        if source["mode"] == "gate" or (state == "NOT_EVALUATED" and (
                source["mode"] == "conditional" or any(w.get("activation") == "conditional" for w in windows))):
            reasons.append("按原文核实触发条件或决定")
        if inherited and source.get("upgrade_review"):
            reasons.append(source["upgrade_review"])
        if predecessors(step):
            reasons.append("核对前置步骤 " + "、".join(predecessors(step)))
        reason = source.get("review_reason") or source.get("review_note")
        if source.get("status", "verified") not in ("verified", "confirmed", "已核") or reason:
            reasons.append(reason or "原文待核")
        common = all("levels" not in w for w in windows)
        value = "。".join(part.rstrip("。") for part in (
            source["trigger"], source["owner"], source["text"], "结果或记录为" + source["output"])) + "。"
        rows.append(dict(id=key, stage=stage, label=STAGES[stage], group=source["title"],
                         topic={"report": "report", "start": "procedure", "end": "end"}.get(stage, "workflow_reference"),
                         level="" if common else labels[level], inherited=inherited, origin_level=origin,
                         section=labels[origin] + "原条" if inherited else "", value=value,
                         scope=windows, branch=branch, trigger_state=state, review="；".join(reasons),
                         inheritance_path=path,
                         dispatch_allowed=False, mode=source["mode"], depends_on=predecessors(step),
                         **{k: source[k] for k in ("owner", "trigger", "output", "timing") if k in source},
                         sources=[dict(location=source['cite'] + (' · 第%d段' % e['paragraph'] if 'paragraph' in e else ' · 物理页%d' % e['page']), quote=e["quote"])
                                  for e in evidence]))
    return dict(preview_only=True, sample_only=sample, version_id=data["version_id"], revision=data.get("revision"),
                level=labels.get(level, ""), phase=phase, branches=list(branches), items=rows, pending=pending, excluded=excluded,
                counts={k: sum(row["stage"] == k for row in rows) for k in STAGES})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--level", type=int, help="分级预案必选，无分级预案省略")
    parser.add_argument("--phase", choices=PHASES)
    parser.add_argument("--branch", action="append", default=[])
    parser.add_argument("--facts", type=Path)
    args = parser.parse_args()
    try:
        result = preview(read_json(args.package), args.level, args.phase, args.branch,
                         read_json(args.facts, exact_decimals=True) if args.facts else None)
    except (ValueError, KeyError, TypeError, OSError) as err:
        parser.error(str(err))
    print(json.dumps(result, ensure_ascii=False, indent=2))
