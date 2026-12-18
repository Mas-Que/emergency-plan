"""Read-only workflow view of the original parser's evidence, without creating dispatch items."""
import re
from unicodedata import normalize

from rules import AGENCY, LEVELS, ITEM

RANK = {level + "级": index for index, level in enumerate("ⅠⅡⅢⅣⅤ", 1)}
BASE = re.compile(r"在(?:州级)?(IV|III|II|I|V|[一二三四五1-5])级响应的?基础上[，,]?(?:加强|采取)以下(?:应急)?措施")
BRANCHES = (("临震", "临震"), ("强有感", "强有感"), ("其他有感地震", "其他有感地震"), ("地震谣传", "地震谣传"),
            ("毗邻地震", "毗邻地震"), ("一般地震事件", "一般事件"), ("预警", "预警"))


def _links(items):
    """Only explicit, unambiguous links between declared response measures count."""
    links = {}
    for item in items:
        target = RANK.get(item["level"])
        if not target or item["topic"] != "workflow" or "响应措施" not in item["section"]:
            continue
        for match in BASE.finditer(normalize("NFKC", item["value"] or "")):
            base = RANK[LEVELS[match[1]]]
            if target >= base or item.get("review") or item.get("difference") or not item.get("sources"):
                links[target] = None
            elif target not in links:
                links[target] = (base, item)
            elif links[target] and links[target][0] != base:
                links[target] = None
    return links


def _classify(item, text):
    section, topic = item["section"], item["topic"]
    if "启动条件调整" in section:
        return "start", "调整启动条件"
    if (re.search("工作总结|总结评估|评估总结|复盘|善后|恢复与?重建|调查评估|征用补偿", section)
            or text.startswith(("生产生活恢复。", "响应结束后", "应急结束后"))):
        return "review", "生产生活恢复" if text.startswith("生产生活恢复。") else ""
    if topic == "end":
        return "end", ""
    if topic == "procedure":
        return "start", "启动程序"
    if "同步报送" in text and item["group"]:
        return "report", item["group"] + "同步报送"
    if re.search("每日.{0,20}报送", text) and "响应措施" in section:
        return "report", "每日报送处置情况"
    if re.search("信息报告|信息报送|震情速报", section):
        return "report", ""
    if re.search("新闻发布|舆情引导|发布信息|预警发布", section + text[:50]):
        return "dispatch", ""
    if re.search("会商|研判|指挥部会议", section + text[:65]):
        return "meet", ""
    if re.search("^.{1,25}向.{1,20}报告", text):
        return "report", ""
    return ("report" if topic == "report" else "dispatch"), ""


def _title(section, text):
    heading = re.sub(r"^[\d.]+\s*", "", section)
    first = re.split("[。；，：]", text)[0]
    if first and len(first) <= 20 and (text.startswith(first + "。") or len(first) >= 7):
        return first
    if "联合值守" in text:
        return "联合值守"
    if "带队" in text and "赶赴火场" in text:
        return "带队赶赴火场"
    if "派员" in text and "进驻" in text:
        return "派员进驻指挥部"
    if "响应措施" in section or "应急行动" in section or "处置措施" in section:
        return text[:21] + ("…" if len(text) > 21 else "")
    return heading or text[:20]


def _evidence(items):
    result = []
    for item in items:
        for ref in item["sources"]:
            match = re.search(r"第\s*(\d+)\s*页", ref["location"])
            entry = dict(location=ref["location"], quote=ref["quote"])
            if match:
                entry["page"] = int(match[1])
            if entry not in result:
                result.append(entry)
    return result


# Preserve the original time wording. A continuous shift is not a reporting deadline.
DEADLINE = re.compile(r"(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>分钟|小时|个工作日|日|天)之?内")
FREQUENCY = re.compile(r"每天|每日|每周|每月|每隔?\d+\s*(?:小时|分钟)|第一时间|立即|随时")


def _explicit_fields(text, trigger):
    # Only materialize outputs literally named in the action. Do not invent completion forms.
    output = re.search(r"(?:形成|编制|提交|出具|补发|填写|制作|制定|制订|报送|印发|下达|汇总|提出)(?![的和及])"
                       r"([^；。，、：:]{0,18}?(?:通知书|报告单|报告|记录表|清单|方案|意见|建议|规划|简报|台账|纪要|登记表|评估表|请示))"
                       r"(?=报|送|交|并|和|及|[；。，、]|$)", text)
    timing = {}
    deadline = DEADLINE.search(text)
    if deadline:
        timing = dict(literal=deadline[0], value=float(deadline["value"]), unit=deadline["unit"])
        clause = re.split("[。；]", text[:deadline.start()])[-1]
        exception = re.match(r"([^，。；]{1,24}(?:情况下|情形下))[，,]", clause)
        if exception:
            trigger = exception[1]
    else:
        when = FREQUENCY.search(text)
        if when:
            timing["literal"] = when[0]
            if when[0] in ("每日", "每天"):
                timing["frequency"] = "daily"
    if timing and trigger:
        timing["anchor"] = trigger
    return timing, output[1] if output and output[1] not in ("建议", "报告", "方案") else ""


def _generic_action(item, text):
    prefix = re.match(r"^(?:\d{1,2}(?:\.\d+)*[.、 ]?)?([^，。；：:]{2,22})[。：:](.+)", text)
    head = prefix[1] if prefix and not AGENCY.match(prefix[1]) and re.search(
        "行动|措施|研判|终止|值守|调度|报送|部署|动员|指挥|宣传|指导|会商|准备|响应|处置|结束|复盘|启动程序|接报|首报|续报|总结评估", prefix[1]) else ""
    if head:
        text = prefix[2]
    stage, title = _classify(item, text)
    if "终止" in head or head in ("应急结束", "响应结束"):
        stage = "end"
    elif re.search("总结评估|复盘", head):
        stage = "review"
    elif re.search("信息报送|接报|上报|首报|续报|终报", head) or re.search("^(?:.{1,22}每日.{1,40}上报|.{1,24}将.{1,18}上报)", text):
        stage = "report"
    elif re.search("会商|研判", head):
        stage = "meet"
    elif re.search("指挥|值守|部署|应急准备|宣传|动员", head):
        stage = "dispatch"
    elif stage in ("dispatch", "meet") and re.search(r"向[^。；，]{2,32}(?:报告|报送|上报)", text[:85]):
        stage = "report"
    if stage == "start" and item["topic"] == "procedure":
        if "决定启动" in text:
            title = "决定启动响应"
        elif "提出启动" in text:
            title = "提出启动建议或请示"
    if not head and not title and re.search(r"级响应$|启动措施$|响应措施$", item["section"]):
        title = text[:21] + ("…" if len(text) > 21 else "")
    return stage, head or title, text


def _named_units(text, pattern):
    # Do not promote an entire coordinated clause or the contents of a report to an organization.
    units = []
    for match in re.finditer(pattern, text):
        for unit in match[1].split("、"):
            if (re.fullmatch(r"[\u4e00-\u9fff（）]{1,23}(?:政府|部门|指挥部|办公室|工作组|专家组|单位|厅|局|办|委|防指|中心|机构)", unit)
                    and not re.search("向|报送|转报|报告|接到|负责|会同|有关情况|组织|通知|要求|开展|启动|应当|同时|及时", unit)
                    and unit not in units):
                units.append(unit)
    return units


def native_nodes(result):
    items = result["items"]
    general = result.get("hazard") == "general" or any(i.get("generalFallback") for i in items)
    links = _links(items)
    owners = {i["level"]: i["value"] for i in items if i["label"] == "启动决定主体"
              and not i.get("review") and not i.get("difference")}
    # Several topics may point to the exact same clause. Prefer the action over incidental reporting.
    selected = {}
    for item in items:
        topic = item["topic"]
        if item.get("sharedLevels") and item["level"] != item["sharedLevels"][0]:
            continue
        if topic not in ("workflow", "report", "end", "procedure") and not (
            topic == "groups" and item["label"] == "工作组职责" and "同步报送" in (item["value"] or "")
            or topic == "command" and "指挥部会议制度" in item["section"]
        ):
            continue
        if item["label"] == "启动决定主体":
            continue
        key = (item["level"], item["section"], item["group"], item["value"])
        if key not in selected or topic == "workflow":
            selected[key] = item

    nodes = []
    reporting = {}
    shared_condition = None
    previous_line = None
    for (level, section, group, value), item in selected.items():
        text = ITEM.sub("", value or "").strip()
        if BASE.match(normalize("NFKC", text)):
            continue
        if general:
            # A list introduction is evidence for its numbered clauses, not an extra task.
            source = next(iter(item.get("sources") or []), {})
            line = source.get("location"), source.get("line")
            numbered = ITEM.match(value or "") or re.match(r"^\d{1,2}\.(?!\d)|^[（(][一二三四五六七八九十]+[）)]", value or "")
            if not numbered and line != previous_line:
                shared_condition = None
            previous_line = line
            intro = re.fullmatch(r"([^。；]+)[，,](?:采取以下(?:应急|响应)?措施|[^，。；]{0,20}工作如下)[：:]", text)
            if intro:
                shared_condition = (level, section, item, intro[1])
                continue
            stage, title, text = _generic_action(item, text)
        else:
            stage, title = _classify(item, text)
        report = re.search(r"以下[^。；：:]{1,30}信息由([^，。；]{2,25}?)立即向[^。；]+报告[：:]$", text)
        if report and "信息报告" in section:
            reporting[level, section] = (item, report[0], report[1])
        parent = reporting.get((level, section)) if ITEM.match(value or "") else None
        origin = RANK.get(level)
        branch = next((label for cue, label in BRANCHES if cue in item.get("branchHeading", section)), "")
        if not branch and result.get("hazard") == "earthquake" and re.fullmatch(r"[\d.]+\s*应急处置措施", section):
            branch = "专项事件待核"
        if "流程图" in section:
            branch = "附件流程待核"
        phase = ("recovery" if stage == "review" else "before_response" if "先期处置" in section or branch == "预警"
                 else "active_response" if origin or stage == "end" else "any_time")
        window = dict(phase=phase, note=section)
        basis = [item]
        if parent:
            basis.append(parent[0])
            title = "立即报告 · " + text.rstrip("。；")
        reasons = [item["review"]] if item.get("review") else []
        if item.get("sharedLevels"):
            window["levels"] = [RANK[rank] for rank in item["sharedLevels"]]
            origin = None
        elif origin:
            window["levels"] = [origin]
            if "响应措施" in section and stage in ("report", "meet", "dispatch") and not branch:
                for target in sorted(links, reverse=True):
                    if links[target] and links[target][0] in window["levels"]:
                        window["levels"].append(target)
                        basis.append(links[target][1])
                if len(basis) > 1:
                    window["note"] += "，承接依据见" + "、".join(i["section"] for i in basis[1:])
                    if re.search("带队|赴火场|随行|增派", text):
                        reasons.append("升级时核对带队及已赴场安排，避免重复派出")
        if branch.endswith("待核") or (level and "levels" not in window):
            reasons.append("适用范围待核")
        if not value or item.get("difference") or not item.get("sources"):
            reasons.append("请核实原文与校正内容")
        trigger = re.match(r"^(?:(?:当|符合|发生)[^，,。；]{1,50}|[^，,。；]{2,45}(?:时|后)|根据[^，,。；]{1,30}(?:请求|需要|要求))(?=[，,。；])", text)
        condition = re.search("视情|根据需要|必要时|按需|酌情", text)
        owner = owners.get(level) if item["topic"] == "procedure" else group
        if not owner:
            actor = re.match(r"^(?:由)?((?:州|县|各级|各县|火灾发生地)[^，。；：]{0,22}?(?:人民政府|指挥部办公室|森防指办公室|森防指|局|支队|指挥长|工作组))(?=负责|组织|立即|应当|应|向|指挥|指导|协调|带队|视情|要|根据|逐级)", text)
            owner = actor[1] if actor else ""
        if "各级森防指逐级" in text and "信息报告" in section:
            owner = "各级森防指"
        if "由启动应急响应的应急指挥机构决定终止" in text:
            owner = "启动应急响应的应急指挥机构"
        if parent:
            owner = parent[2]
        daily = re.search(r"^([^，。；]{2,40})按照职能职责.{0,20}每日向", text)
        if daily:
            owner = daily[1]
        if not owner:
            subject = text[trigger.end()+1:] if trigger else text
            actor = AGENCY.match(subject) or AGENCY.match(text)
            if not actor and re.match(r"^(?:根据|按照|在).{1,38}?[，,]", text):
                actor = AGENCY.match(re.split("[，,]", text, maxsplit=1)[1])
            if actor:
                owner = actor[1]
        if general and not group and re.search("向|报送|接到|启动|会同|召集|组织召开|率领|通知|开展|根据|负责|组织专家", owner or ""):
            owner = ""
        if not owner:
            reasons.append("责任主体待核")
        gate = trigger[0] if trigger else ""
        if shared_condition and shared_condition[:2] == (level, section):
            basis.append(shared_condition[2])
            gate = gate or shared_condition[3]
        timing, output = _explicit_fields(text, gate)
        nodes.append(dict(id="native-" + item["id"], itemId=item["id"], stage=stage,
                          title=title or _title(section, text) or item["label"],
                          text=parent[1] + value if parent else value or "",
                          mode="gate" if stage in ("start", "end") else "conditional" if condition or parent or general and gate else "",
                          trigger=text.rstrip("。；") if parent else gate or (condition[0] if condition else ""),
                          owner=owner, output=output, cite=section, evidence=_evidence(basis),
                          scope=[] if level and "levels" not in window else [window], branch=branch,
                          originLevel=origin, dependsOn=[], review="；".join(reasons),
                          timing={"literal": "立即"} if parent else timing,
                          triggerExpression=None, dispatchAllowed=False))
        if general:
            recipients = _named_units(text, r"向([^，。；：]{2,38}?)(?:及时|立即|书面|电话|如实|逐级)?(?:报告|报送|上报|通报)")
            participants = _named_units(text, r"会同([^，。；：]{2,38}?)(?:共同|开展|组织|召开|进行|会商|研判|制定|研究|做好|核实)")
            if recipients:
                nodes[-1]["recipients"] = recipients
            if participants:
                nodes[-1]["participants"] = participants
    return nodes
