#!/usr/bin/env python3
"""Compile, evaluate, and store versioned emergency-plan draft rules."""

import argparse
import json
import sqlite3
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

from check_plan import LEVEL_RECORDS, require_distinct_output, validate
from source_review import extraction_digest

from skill_import import (level_numbers, OPERATORS, PHASES, SCHEMA_VERSION, ensure, field_definitions,
                          identifier, keyed, predecessors, records, sha256_value, text, typed_value,
                          validate_expression, validate_package, validate_scope)

MATCH, NO_MATCH, PENDING = "MATCH", "NO_MATCH", "PENDING"


def attach_scopes(draft, config, collection):
    source = draft.get(collection, [])
    scope_items = keyed(config.get(collection, []), "source_index", f"workflow.{collection}")
    ensure(all(index <= len(source) for index in scope_items), f"workflow.{collection} 引用未登记条目")
    for index, record in enumerate(source, 1):
        mapping = scope_items.get(index, {})
        item = {"id": record.get("id", f"{collection}-{index}"), "source": record, "scope": mapping.get("scope")}
        if collection == "steps" and "depends_on" in mapping:
            supplied = mapping["depends_on"]
            ensure(isinstance(supplied, list) and all(identifier(ref) for ref in supplied)
                   and len(supplied) == len(set(supplied)), f"workflow.steps[{index}] 前置步骤格式错误")
            item["depends_on"] = list(dict.fromkeys([*record.get("depends_on", []), *supplied]))
            item["dependency_note"] = mapping.get("dependency_note")
        yield item


def compile_plan(draft, config):
    """Bind reviewed expressions to the exact extraction and preserve every source record."""
    errors = validate(draft)
    ensure(not errors, "\n".join(errors))
    fingerprint = draft["plan"].get("sha256")
    digest = extraction_digest(draft)
    ensure(isinstance(config, dict) and sha256_value(fingerprint) and config.get("source_sha256") == fingerprint
           and config.get("extraction_sha256") == digest, "业务配置的原件指纹或拆解指纹与草案不匹配")
    configured = records(config.get("levels"), "配置 levels")
    package_levels = []
    for level in draft["levels"]:
        num = level_numbers(draft["plan"]).get(level["name"])
        related = [item for item in configured if item.get("level") == num]
        ensure(len(related) == 1, f"配置须为 {level['name']} 提供唯一判据清单")
        config_level = related[0]
        ensure("match" not in level or level["match"] == config_level.get("match"),
               f"{level['name']} 判据组合与草案不一致")
        criteria = keyed(config_level.get("criteria"), "source_index", f"{level['name']}判据配置")
        ensure(set(criteria) == set(range(1, len(level["conditions"]) + 1)), f"{level['name']} 未逐条覆盖原文判据")
        rules = [
            {**criteria[index], "source": source}
            for index, source in enumerate(level["conditions"], 1)
        ]
        package_levels.append({
            "level": num, "name": level["name"], "match": config_level.get("match"),
            "criteria": rules, "details": {key: level[key] for key in LEVEL_RECORDS},
        })
    ensure(len(configured) == len(package_levels), "配置额外登记了草案之外的响应等级")
    workflow = config.get("workflow", {})
    ensure(isinstance(workflow, dict), "workflow 须为对象")
    package = {
        "schema_version": SCHEMA_VERSION, "version_id": config.get("version_id"), "revision": config.get("revision", 1),
        "hazard": config.get("hazard"), "source": draft["plan"], "extraction_sha256": digest,
        "fields": config.get("fields"), "levels": package_levels,
        **{category: list(attach_scopes(draft, workflow, category)) for category in ("groups", "steps", "member_duties")},
    }
    if "event_scope" in config:
        package["event_scope"] = config["event_scope"]
    validate_package(package)
    return deepcopy(package)


def combine(operator, results):
    decisive = MATCH if operator == "any" else NO_MATCH
    default = NO_MATCH if operator == "any" else MATCH
    if any(state == decisive for state, _, _ in results):
        return decisive, set(), set()
    waiting = [(fields, reasons) for state, fields, reasons in results if state == PENDING]
    if not waiting:
        return default, set(), set()
    return PENDING, set().union(*(f for f, _ in waiting)), set().union(*(r for _, r in waiting))


def manual_nodes(expr, key):
    if "manual" in expr:
        yield key, expr["manual"]
    for op in ("any", "all"):
        for index, item in enumerate(expr.get(op, []), 1):
            yield from manual_nodes(item, f"{key}/{index}")


def expression_result(expr, facts, fields, reviews, key):
    if "manual" in expr:
        if key in reviews:
            return (MATCH if reviews[key]["matched"] else NO_MATCH), set(), set()
        return PENDING, set(), {key}
    if "field" in expr:
        key = expr["field"]
        if facts.get(key) is None:
            return PENDING, {key}, set()
        passed = OPERATORS[expr["op"]](facts[key], typed_value(fields[key], expr["value"]))
        return MATCH if passed else NO_MATCH, set(), set()
    op, items = next(iter(expr.items()))
    return combine(op, [
        expression_result(item, facts, fields, reviews, f"{key}/{index}")
        for index, item in enumerate(items, 1)
    ])


def identity(package):
    return {k: package[k] for k in ("version_id", "revision", "hazard")}


def fact_digest(facts):
    numeric = {}
    for key, value in facts.items():
        if isinstance(value, Decimal):
            sign, digits, exponent = value.as_tuple()
            coefficient = "".join(map(str, digits))
            trimmed = coefficient.rstrip("0")
            numeric[key] = (sign, trimmed, exponent + len(coefficient) - len(trimmed)) if trimmed else (0, "0", 0)
        else:
            numeric[key] = value
    return extraction_digest(numeric)


def evaluate(package, values, reviews=None, *, event_id=None):
    """Return explainable matches, unknowns, and a unique preview recommendation when supported."""
    validate_package(package)
    fields = field_definitions(package["fields"])
    ensure(isinstance(values, dict) and all(isinstance(key, str) for key in values), "事件输入须为字段值对象")
    unknown = set(values) - fields.keys()
    ensure(not unknown, f"事件输入包含未登记字段：{', '.join(sorted(unknown))}")
    facts = {key: typed_value(fields[key], value, input_value=True)
             for key, value in values.items() if value is not None}
    manuals = dict(
        node
        for level in package["levels"]
        for rule in level["criteria"]
        for node in manual_nodes(rule["expression"], rule["id"])
    )
    ensure(event_id is None or text(event_id), "事件 ID 须为非空文本")
    context = {
        "event_id": event_id, "version_id": package["version_id"], "revision": package["revision"],
        "package_sha256": extraction_digest(package),
        "facts_sha256": fact_digest(facts),
    }
    decisions = {}
    if reviews is not None:
        ensure(event_id is not None and isinstance(reviews, dict) and reviews.get("context") == context,
               "人工核定须与同一事件、预案版本及修订内容、现场事实快照绑定")
        decisions = reviews.get("decisions")
    reviews = decisions
    ensure(isinstance(reviews, dict), "人工核定须为以判据节点编号为键的对象")
    for key, record in reviews.items():
        ensure(key in manuals, f"人工核定编号未登记：{key}")
        ensure(isinstance(record, dict) and type(record.get("matched")) is bool
               and text(record.get("reviewer")) and text(record.get("basis")),
               f"{key} 须提供 matched、reviewer 和 basis")

    def pending_reviews(keys):
        return [{"key": key, "reason": manuals[key]} for key in sorted(keys)]

    result_context = {
        **identity(package), "preview_only": True, "formal_action": False,
        "source_status": package["source"]["source_status"], "source_issues": package["source"].get("issues", []),
        "review_context": context,
    }
    scope = package.get("event_scope")
    if scope:
        state, missing, _ = expression_result(scope["expression"], facts, fields, {}, "event_scope")
        result_context["event_scope"] = {"state": state, "cite": scope["cite"], "missing_fields": sorted(missing)}
        if state != MATCH:
            result_context["event_scope"]["note"] = scope["pending_note" if state == PENDING else "out_of_scope_note"]
            return {
                **result_context, "status": "SCOPE_REVIEW" if state == PENDING else "OUT_OF_SCOPE",
                "suggested_level": None, "matched_levels": [], "pending_levels": [], "levels": [], "review_inputs": {},
            }

    outcomes = []
    for level in sorted(package["levels"], key=lambda row: row["level"]):
        results, rules = [], []
        for rule in level["criteria"]:
            result = expression_result(rule["expression"], facts, fields, reviews, rule["id"])
            results.append(result)
            state, missing, manual = result
            source = rule["source"]
            rules.append({
                "id": rule["id"], "state": state, "missing_fields": sorted(missing),
                "pending_reviews": pending_reviews(manual), "text": source["text"], "cite": source["cite"],
            })
        state, missing, manual = combine(level["match"], results)
        outcomes.append({
            "level": level["level"], "name": level["name"], "state": state, "missing_fields": sorted(missing),
            "pending_reviews": pending_reviews(manual), "rules": rules,
        })
    matched = [row["level"] for row in outcomes if row["state"] == MATCH]
    pending = [row["level"] for row in outcomes if row["state"] == PENDING]
    suggested = matched[0] if len(matched) == 1 and not pending else None
    return {
        **result_context,
        "review_inputs": {
            key: {name: record[name] for name in ("matched", "reviewer", "basis")} for key, record in reviews.items()
        },
        "status": "UNGRADED" if not outcomes else "SUGGESTED" if suggested else ("REVIEW" if pending or matched else "NO_MATCH"),
        "suggested_level": suggested, "matched_levels": matched, "pending_levels": pending, "levels": outcomes,
    }


def workflow_preview(package, level=None, phase=None, completed=()):
    """Project applicable organization and tasks without dispatching or declaring a response."""
    validate_package(package)
    profiles = {entry["level"]: entry["details"] for entry in package["levels"]}
    ensure(level is None or (type(level) is int and level in profiles), "所选响应等级未登记")
    ensure(phase is None or phase in PHASES, "所选阶段未登记")
    ensure(isinstance(completed, (list, tuple, set)) and all(identifier(step) for step in completed),
           "已完成列表须为流程 ID 数组")
    completed = set(completed)
    dependencies = {step["id"]: set(predecessors(step)) for step in package["steps"]}
    ensure(completed <= dependencies.keys(), "已完成列表包含未知流程 ID")
    ensure(all(dependencies[key] <= completed for key in completed), "已完成步骤仍有未完成的前置步骤")

    def select(items, *, require_phase=False):
        selected = []
        for item in items:
            scope = item.get("scope")
            if scope is None:
                selected.append({**item, "state": "SCOPE_UNCONFIRMED"})
                continue
            windows = [
                window for window in scope
                if (level is None or "levels" not in window or level in window["levels"])
                and (phase is None or window.get("phase") in (None, phase, "any_time"))
            ]
            if not windows:
                continue
            before = set(predecessors(item)) - completed
            bound = [
                window for window in windows if (not require_phase or "phase" in window)
                and
                (level is not None or "levels" not in window)
                and (phase is not None or window.get("phase") in (None, "any_time"))
            ]
            if not bound:
                state = "SCOPE_UNCONFIRMED"
            elif before:
                state = "WAITING_FOR_PREDECESSORS"
            elif item["id"] in completed:
                state = "COMPLETED"
            elif item["source"].get("mode") == "conditional" or all(w.get("activation") == "conditional" for w in bound):
                state = "CHECK_TRIGGER"
            else:
                state = "IN_SCOPE"
            selected.append({**item, "scope": windows, "state": state, "unmet_predecessors": sorted(before)})
        return selected

    return {
        **identity(package), "preview_only": True, "trigger_evaluated": False, "level": level, "phase": phase,
        "details": profiles.get(level), "groups": select(package["groups"]),
        "steps": select(package["steps"], require_phase=True),
        "member_duties": select(package["member_duties"]),
    }


def read_json(path, exact_decimals=False):
    return json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal if exact_decimals else float)


def main():
    command = argparse.ArgumentParser(description=__doc__)
    commands = command.add_subparsers(dest="action", required=True)
    digest = commands.add_parser("digest", help="计算草案绑定所用的内容指纹")
    digest.add_argument("draft", type=Path)
    build = commands.add_parser("compile", help="生成机器可读业务包")
    for name in ("draft", "config", "output"):
        build.add_argument(name, type=Path)
    check = commands.add_parser("validate", help="校验业务包")
    check.add_argument("package", type=Path)
    for name in ("evaluate", "evaluate-db", "workflow", "workflow-db"):
        run = commands.add_parser(name, help="按事实试算候选等级" if name.startswith("evaluate") else "查看队伍与流程")
        if name.endswith("-db"):
            run.add_argument("database", type=Path)
            run.add_argument("version_id")
            run.add_argument("--revision", type=int)
        else:
            run.add_argument("package", type=Path)
        if name.startswith("evaluate"):
            run.add_argument("facts", type=Path)
            run.add_argument("--reviews", type=Path, help="按人工节点编号提供核定结论和依据")
            run.add_argument("--event-id", help="人工核定的事件绑定标识")
        else:
            run.add_argument("--level", type=int)
            run.add_argument("--phase", choices=PHASES)
            run.add_argument("--completed", nargs="*", default=[])
    save = commands.add_parser("save", help="事务保存至 SQLite")
    save.add_argument("package", type=Path)
    save.add_argument("database", type=Path)
    load = commands.add_parser("load", help="从 SQLite 读取业务包")
    load.add_argument("database", type=Path)
    load.add_argument("version_id")
    load.add_argument("--revision", type=int)
    audit = commands.add_parser("audit", help="只读核对 SQLite 版本、条目与视图")
    audit.add_argument("database", type=Path)
    args = command.parse_args()

    try:
        if args.action == "digest":
            print(extraction_digest(read_json(args.draft)))
            return
        if args.action == "compile":
            require_distinct_output(args.output, (args.draft, args.config))
            package = compile_plan(read_json(args.draft), read_json(args.config))
            args.output.write_text(json.dumps(package, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
            return
        if args.action in ("audit", "load") or args.action.endswith("-db"):
            from contextlib import closing
            from plan_store import audit as audit_db, connect, load as load_plan

            with closing(connect(args.database, writable=False)) as conn:
                if args.action == "audit":
                    result = audit_db(conn)
                    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
                    command.exit(int(result["status"] != "PASS"))
                package = load_plan(conn, args.version_id, args.revision)
            action = args.action.removesuffix("-db")
        else:
            package = read_json(args.package)
            action = args.action
        if action == "load":
            result = package
        elif action == "evaluate":
            reviews = read_json(args.reviews) if args.reviews else None
            result = evaluate(package, read_json(args.facts, exact_decimals=True), reviews, event_id=args.event_id)
        elif action == "workflow":
            result = workflow_preview(package, args.level, args.phase, args.completed)
        elif action == "save":
            from contextlib import closing
            from plan_store import connect, save as save_plan

            require_distinct_output(args.database, (args.package,))
            with closing(connect(args.database)) as conn:
                status = save_plan(conn, package)
            result = {**identity(package), "status": status}
        else:
            validate_package(package)
            result = {**identity(package), "status": "valid"}
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, OSError, KeyError, RecursionError, sqlite3.Error) as exc:
        command.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
