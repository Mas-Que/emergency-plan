#!/usr/bin/env python3
"""按来源清单在本地重放预案，先验原件，再输出逐份差异。"""
import argparse
import hashlib
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

from check_plan import require_distinct_output
from documents import read_document
from extract import RULE_VERSION, run
from skill_import import ensure
from web_source import read_web
from plan_review import SKILL_VERSION, annotate


def norm(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


def cited(lines, entry):
    # Blank lines and layout artefacts can be skipped between copied lines on a PDF page.
    source = lines.get(entry["location"], "")
    offset = 0
    if not entry.get("quote", "").strip():
        return False
    for part in entry["quote"].split("\n"):
        part = norm(part)
        at = source.find(part, offset)
        if at == -1:
            return False
        offset = at + len(part)
    return True


def measure(row, pages, result):
    nodes = result["workflowNodes"]
    tiers = {"省级": "province", "州级": "city", "市级": "city", "县级": "county", "区级": "county",
             "国家级": "national", "乡镇级": "township", "村社级": "village", "单位级": "unit"}
    level = result["metadata"]["planLevel"]
    ranks = sorted("ⅠⅡⅢⅣⅤ".index(r[0]) + 1 for r in result["levels"])
    lines = {loc: norm("".join(body)) for loc, body, _, _ in pages}
    bad = [n["id"] for n in nodes if not n.get("evidence") or any(not cited(lines, e) for e in n["evidence"])]
    ensure(not bad and len({n["id"] for n in nodes}) == len(nodes), f"{row['id']} 引文缺失或失配、节点编号重复")
    ensure(all(n.get("dispatchAllowed") is False for n in nodes), "出现非只读节点")
    stats = {k: sum(bool(n.get(k)) for n in nodes)
             for k in ("owner", "timing", "recipients", "participants", "trigger", "output")}
    stats.update(id=row["id"], levels=ranks, tier=level, tierMatch=tiers.get(level) == row["level"] if level else None,
                 nodes=len(nodes), evidence=len(nodes) - len(bad),
                 stages=sorted(set(n["stage"] for n in nodes)), reviewed=sum(bool(n.get("review")) for n in nodes))
    if profile := result.get("planProfile"):
        tier = profile["tier"]
        actions = result["actionReview"]["actions"]
        signals = result["responseReview"]
        raw = {loc: body for loc, body, _, _ in pages}
        raw["网页标题"] = [result.get("webSource", {}).get("title", "")]
        checked = (profile["evidence"] + signals["clues"] + signals["signals"] +
                   result["indicatorReview"] + actions)
        checked.extend(c[key] for c in signals["clues"]+signals["signals"] for key in ("heading","definition") if key in c)
        for c in checked:
            values = raw.get(c["location"], [])
            quote = c.get("quote", c.get("context", ""))
            ensure(quote and 1 <= c["line"] <= c.get("endLine", c["line"]) <= len(values) and quote in "\n".join(values[c["line"]-1:c.get("endLine", c["line"])])
                   and c.get("literal", "") in quote and c.get("text", "") in quote,
                   f"{row['id']} 复核依据不在所引原行")
        ensure(len({a["id"] for a in actions}) == len(actions) and
               all(a["dispatchAllowed"] is False and a["reviewRequired"] is True for a in actions),
               "复核动作标识重复或越过只读边界")
        stats.update(profileTier=tier, profileTierMatch=tiers.get(tier) == row["level"] if tier else None,
                     tierBasis=profile["tierBasis"], profileWarnings=profile["warnings"],
                     topics=profile["topics"], reviewedActions=len(actions), indicators=len(result["indicatorReview"]),
                     observedForms=signals["observedForms"], checkedClues=len(checked),
                     decisionCandidates=signals["decisionCandidates"], otherCandidates=signals["otherCandidates"],
                     unconfirmedDecision=signals["unconfirmedDecision"], unassignedCandidates=signals["unassignedCandidates"],
                     linkedApprovals=signals["approvalChainCandidates"], implementation=signals["implementationCandidates"],
                     limited=any((signals["truncated"], result["actionReview"]["truncated"],
                                  result["actionReview"]["indicatorsTruncated"])))
    if scope := result.get("responseReview"):
        stats.update(localCandidates=sorted("ⅠⅡⅢⅣⅤ".index(r[0]) + 1 for r in scope["localCandidates"]),
                     sharedOrConflicting=scope["sharedOrConflicting"], clues=len(scope["clues"]))
    if "expected" in row:
        gold = row["expected"]
        needle = norm(gold["action"])
        ensure(needle and needle in norm("".join(lines.values())), "验收动作不在原文中")
        hits = sorted({n["stage"] for n in nodes if needle in norm(n["text"])})
        stats.update(foundStages=hits, actionMatch=gold["stage"] in hits,
                     levelMatch=sorted(gold["levels"]) == ranks if gold["levels"] is not None else None)
        if "actionReview" in result:
            supplemental = sorted({a["stage"] for a in result["actionReview"]["actions"] if needle in norm(a["text"])})
            stats.update(actionReviewStages=supplemental, actionReviewMatch=gold["stage"] in supplemental,
                         combinedMatch=stats["actionMatch"] or gold["stage"] in supplemental)
        if gold["levels"] is not None and stats.get("localCandidates"):
            stats["candidateMatch"] = sorted(gold["levels"]) == stats["localCandidates"]
    return stats


def replay(rows, source_dir, split=None):
    seen, bodies, hosts = set(), set(), {"dev": set(), "test": set()}
    for row in rows:
        source_id = row["id"]
        ensure(re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", source_id) and source_id not in seen, "无效或重复的来源编号")
        ensure(row["sha256"] not in seen and re.fullmatch("[a-f0-9]{64}", row["sha256"]), "原件重复或摘要格式错误")
        seen.update([source_id, row["sha256"]])
        if "textSha256" in row:
            digest = row["textSha256"]
            ensure(digest not in bodies and re.fullmatch("[a-f0-9]{64}",digest), "正文重复或摘要格式错误")
            bodies.add(digest)
        ensure(row["split"] in ("dev", "test", "reserve") and row["kind"] in ("pdf", "html"), "不支持的样本组或格式")
        if row["split"] in hosts:
            hosts[row["split"]].add(urlsplit(row["url"]).hostname)
        if row["split"] == "test":
            ensure("expected" in row, "验收样本缺少独立标注")
    ensure(not hosts["test"].intersection(hosts["dev"]), "开发与验收样本的来源站点有重叠")
    output = []
    for row in rows:
        if split and row["split"] != split:
            continue
        path = source_dir / row["id"]
        ensure(path.is_file() and not path.is_symlink(), f"{path.name} 原件不存在或为符号链接")
        ensure(hashlib.sha256(path.read_bytes()).hexdigest() == row["sha256"], f"{path.name} 原件已变化")
        if row["kind"] == "html":
            title, pages, _ = read_web(path)
        else:
            title, pages = row["title"], read_document(path, "pdf")
        result = json.loads(run(path, row["kind"], title, pages=pages))
        if row.get("textSha256"):
            text = norm("".join(part for _, lines, _, _ in pages for part in lines))
            ensure(hashlib.sha256(text.encode()).hexdigest() == row["textSha256"], f"{path.name} 正文摘要不一致")
        if row["kind"]=="html":
            result["webSource"] = {"title": title}
        annotate(pages, result)
        output.append(measure(row, pages, result))
    ensure(output, "没有选中可复核的样本")
    return dict(skillVersion=SKILL_VERSION, ruleVersion=RULE_VERSION, results=output)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("manifest", type=Path)
    cli.add_argument("sources", type=Path)
    cli.add_argument("--split", choices=("dev", "test", "reserve"))
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    try:
        rows = json.loads(args.manifest.read_text(encoding="utf-8"))
        require_distinct_output(args.output, [args.manifest] + [args.sources / r["id"] for r in rows])
        data = replay(rows, args.sources, args.split)
        data["manifestSha256"] = hashlib.sha256(args.manifest.read_bytes()).hexdigest()
        args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Skill {SKILL_VERSION}，基础解析 {RULE_VERSION}，已核对 {len(data['results'])} 份来源、节点引文及只读状态")
        for field, label in (("profileTierMatch","层级候选与标注一致（有候选）"),
                             ("levelMatch", "原文等级与本级标注一致"), ("candidateMatch", "本级候选与标注一致"),
                             ("actionMatch", "基础节点动作与环节一致"),
                             ("combinedMatch", "基础节点或复核动作与环节一致")):
            checked = [r[field] for r in data["results"] if r.get(field) is not None]
            if checked:
                print(f"{label} {sum(checked)}/{len(checked)}")
        eligible = [r for r in data["results"] if r.get("levelMatch") is not None]
        if eligible:
            missing = sum(not r.get("localCandidates") for r in eligible)
            print(f"有确定等级标注 {len(eligible)} 份，其中未给出本级候选 {missing} 份，空缺不计作匹配")
    except (ValueError, OSError, KeyError, TypeError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
