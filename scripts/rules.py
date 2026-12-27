"""Evidence-first rules for uploaded material. No event evaluation runs here."""
import hashlib
import re
from collections import defaultdict
from unicodedata import normalize

LEVELS = {n: f"{r}级" for i, (cn, r) in enumerate(zip("一二三四五", ("Ⅰ", "Ⅱ", "Ⅲ", "Ⅳ", "Ⅴ")), 1)
          for n in (cn, str(i), normalize("NFKC", r))}
LEVEL = re.compile(r"^(?:州级)?(IV|III|II|I|V|[一二三四五1-5])\s*级(?:[\u4e00-\u9fff]{0,8})?响应")
NUMBERED = re.compile(r"^(\d+(?:\.\d+){0,5})\s*[、．.]?\s*([\u4e00-\u9fffⅠⅡⅢⅣⅤA-Z].{0,95})$")
ITEM = re.compile(r"^[（(]\d{1,2}[）)]|^[①②③④⑤⑥⑦⑧⑨⑩]|^\d{1,2}、")
GROUP = re.compile(r"^(?:[一二三四五六七八九十]{1,3}、|[（(]\d{1,2}[）)])([^，。；：]{2,19}组)(?:[（(]([^）)]+)[）)])?\s*$")
FIELD_THRESHOLD = re.compile(r"(?:[≥≤><]|超过|不少于|不超过|达到|小于|大于)?\s*\d+(?:\.\d+)?\s*(?:公顷|小时|毫米|人|支|年一遇|米|级)")
TOPICS = {
    "criteria": "启动条件", "procedure": "启动程序", "command": "指挥体系",
    "groups": "组织机构", "dispatch": "力量调度", "workflow": "救援处置",
    "report": "信息报送与发布", "end": "响应调整与终止",
}
BRANCHES = (("临震", "临震"), ("强有感", "强有感"), ("其他有感地震", "其他有感地震"), ("有感地震事件", "有感地震"),
            ("地震谣传", "地震谣传"), ("毗邻地震", "毗邻地震"), ("一般地震事件", "一般事件"),
            ("其他地震事件", "其他地震事件"), ("预警", "预警"), ("汛前", "汛前"),
            ("预案准备", "预案准备"), ("预防为主", "预防为主"))


def special_branch(section, hazard="", parent=""):
    if "流程图" in section:
        return "附件流程待核"
    for cue, label in BRANCHES:
        if cue in section or cue in parent:
            return label
    if hazard == "earthquake" and re.fullmatch(r"[\d.]+\s*应急处置措施", section):
        return "专项事件待核"
    return ""


def compact(text):
    return re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text).strip()


def detect_hazard(name, pages):
    # A reference to another plan in the preamble does not identify this document.
    cover = "".join("".join(lines) for _, lines, _, _ in pages[:3])
    for text in [re.sub(r"\s", "", name), re.sub(r"\s", "", cover).split("预案", 1)[0]]:
        for key, cue in (("forest", "森林草原火灾"), ("flood", "防汛抗旱"), ("earthquake", "地震应急")):
            if cue in text:
                return key
        if "预案" in text and not re.fullmatch(r"(?:综合|应急)?预案(?:\.[a-zA-Z]+)?", text):
            break
    return "general"


AGENCY = re.compile(
    r"^(?:由|经)?(办公室|值班室|指挥中心|指挥部|工作组|专家组|牵头单位|(?:各|省|州|市|县|区|乡|镇|事发地|属地|值班|指挥|应急|领导|现场|工作|专家|"
    r"通信|防办|救援|相关|有关|接报|事故|地方|企业|本级|办公室|监测|调度|综合|信息)[^，。；：:]{0,28}?"
    r"(?:领导小组办公室|办公室|主任|领导小组|指挥部|指挥中心|指挥长|小组|处|局|办|厅|政府|部门|单位|企业|"
    r"专班|中心|公司|人员|领导|班组|工作组|值班室|救援队|组|防指|防办|指挥机构))"
    r"(?=在|对|接到|收到|接收|应|要|向|按|组织|召集|召开|根据|立即|迅速|请|负责|牵头|会同|视|决定|研究|"
    r"及时|每日|启动|提出|上报|报告|协调|指导|督促|设立|通知|开展|将|采取|下达|宣布|调集|分析|落实|制订|制定|形成|编制|率|[：:])")

RANK_TOKEN = r"(?:IV|III|II|I|V|[一二三四五1-5])"
# The last 级 is essential. In “5 县级应急响应”, 5 is a chapter, not a fifth rank.
RANK_SERIES = rf"{RANK_TOKEN}(?:级?[、,及和与或]{RANK_TOKEN})*级"
RANK_LIST = rf"^(?:州级|省级|市级|县级|区级)?({RANK_SERIES})"
RANK_HEADING = re.compile(RANK_LIST + r"(?:(?:防汛|抗旱|救助)?应急)?响应(?:\([红橙黄蓝]色预警\))?(?:启动条件|启动程序|响应措施|工作要求|行动|措施|条件|程序|终止|结束|及?处置)?(?:\([^()]{1,12}\))?$")
RANK_DECLARE = re.compile(r"(?:应急)?响应(?:等级|级别|层级)?(?:原则上|,一般|一般)?(?:由|从|按)?(?:高到低|低到高|高至低|低至高)?"
                          r"(?:划分为|分为|分成|设定为?|设置为?|分设|分):?(?:[一二三四五1-5]个?(?:(?:等级|级别)[,:]?|级:|级,依次为:?))?"
                          rf"({RANK_TOKEN}级?(?:[、,及和与]{RANK_TOKEN}级?)+)")
RANK_ACTION = re.compile(rf"(?:启动|发布|进入)(?:本级|[省市州县区]级)?(?:防汛|抗旱|救助)?({RANK_SERIES})(?:应急)?响应")
LEADING_ACTION = re.compile(rf"^({RANK_SERIES})(?:应急)?响应(?=[:。]|启动条件|启动标准|由|措施)")
RESPONSIBILITY = re.compile(RANK_LIST + r"(?:应急)?响应由[^。；，]{2,30}负责")
CN_HEADING = re.compile(r"^(第[一二三四五六七八九十百零0-9]+[章节]|[一二三四五六七八九十百]+、|\([一二三四五六七八九十百]+\))(.+)$")
ACTION_HEADING = re.compile(
    r"^(?:启动条件|响应条件|启动程序|响应启动|启动措施|响应措施|响应行动|应急响应|应急处置|"
    r"先期处置|现场处置|信息报告|信息报送|接报|会商研判|研判会商|应急结束|响应结束|"
    r"响应终止|终止响应|总结评估|调查评估|善后处置|恢复重建|预警行动|预警响应|后期处置)$")


def _rank_list(match):
    return list(dict.fromkeys(LEVELS[t] for t in re.findall(RANK_TOKEN, match[1])))


def declared_ranks(text):
    """Only enumerated response numbers. Do not infer ranks from counts or warning colors."""
    norm = re.sub(r"\s+|\((?:特别重大|重大|较大|一般|特大)[^()]{0,15}\)", "", normalize("NFKC", text))
    match = next((m for m in RANK_DECLARE.finditer(norm)
                  if not re.search(r"预警(?:应急)?$", norm[:m.start()])), None)
    if match and ("级" in match[1] or re.match(r"[一二三四五1-5]个(?:级别|等级)", norm[match.end():])):
        return _rank_list(match)
    return []


def _subject_blocks(lines):
    """One paragraph may assign a follow-up action to a different unit."""
    if len(lines) != 1:
        yield lines
        return
    location, index, raw = lines[0]
    start = 0
    for match in re.finditer(r"。(?=\S)", raw):
        if not start and re.fullmatch(r"\d{1,2}\.[^。；，]{2,12}", raw[:match.start()]):
            continue
        following = raw[match.end():match.end()+55]
        if AGENCY.match(following) or RESPONSIBILITY.match(normalize("NFKC", following)):
            yield [(location, index, raw[start:match.end()])]
            start = match.end()
    yield [(location, index, raw[start:])]


def general_sections(pages, issues):
    """Preserve numeric and Chinese heading scopes, including joint response chapters."""
    headings = {}
    paragraph = []
    group = attach = ""
    in_contents = False
    order = []
    order_ref = inclusive_ref = None
    # Plain Word tables of contents may lack leader dots and even a 目录 title.
    starts = [(loc, n) for loc, rows, _, _ in pages for n, row in enumerate(rows, 1)
              if re.fullmatch(r"(?:1[.、．]?|一、|第一章)?\s*总\s*则", normalize("NFKC", row).strip())]
    skip_to = starts[-1] if len(starts) > 1 or starts and any(
        re.match(r"^附件[:：1-9]", row.strip()) for _, rows, _, _ in pages[:15] for row in rows) else None

    def take():
        if not paragraph:
            return []
        basis = list(headings.values())
        no, title = basis[-1][:2] if basis else ("", "正文")
        ranks = next((h[2] for h in reversed(basis) if h[2]), [])
        branch = next((h[1] for h in basis if re.search("预警行动|预警响应|临震应急|有感地震事件|地震谣传事件|毗邻地震事件", h[1])), "")
        if branch and branch != title:
            title = branch + " / " + title
        lines = paragraph[:]
        paragraph.clear()
        slices = [lines] if group or re.search("职责|条件|标准", title) else _subject_blocks(lines)
        result = []
        for block in slices:
            content = normalize("NFKC", assemble(block))
            action = re.sub(r"^(?:[（(][一二三四五六七八九十\d]+[）)]|[①-⑳]|\d{1,2}[.、](?!\d))\s*", "", assemble(block))
            action = re.sub(r"\s", "", normalize("NFKC", action))
            declared = RESPONSIBILITY.match(content) or LEADING_ACTION.match(action)
            if not declared and re.match(r"^(?:当|发布|出现|达到|接到)[^。；;]{1,45}预警", action):
                links = list(RANK_ACTION.finditer(action))
                if len(links) == 1:
                    declared = links[0]
            applies_to = _rank_list(declared) if declared and not ranks else ranks
            refs = [h[3] for h in basis]
            # Expand an upper range only with the declared order and explicit inclusive boundary.
            response = re.match(r"^(?:本预案设定的)?(.{1,8}级(?:以上)?响应)启动后", content)
            scope = response[1] if response else title
            upper = re.fullmatch(rf"({RANK_TOKEN})级以上响应", scope)
            if upper and inclusive_ref and LEVELS[upper[1]] in order:
                applies_to = order[:order.index(LEVELS[upper[1]])+1]
                refs.extend([order_ref, inclusive_ref])
            elif response and not ranks and RANK_HEADING.fullmatch(scope):
                applies_to = _rank_list(RANK_HEADING.fullmatch(scope))
            result.extend((no, title, attach, rank, group, block, applies_to, refs)
                          for rank in applies_to or [""])
        return result

    for location, rows, _, _ in pages:
        table = False
        for index, raw in enumerate(rows, 1):
            if skip_to:
                if (location, index) != skip_to:
                    continue
                skip_to = None
            line = compact(raw)
            if not line or re.fullmatch(r"[-—\s]*\d+[-—\s]*", line):
                continue
            norm = re.sub(r"\s+", "", normalize("NFKC", line))
            if norm == "目录":
                in_contents = True
                continue
            if re.search(r"[.．…·]{3,}", norm):
                continue
            if in_contents:
                if not re.match(r"^(?:1[.、]?|一、|第一章)(?!\d)", norm) or re.search(r"[\t\x13-\x15]|\s\d+$", raw):
                    continue
                in_contents = False
            declaration = re.search(rf"由高到低分为({RANK_TOKEN}级(?:、{RANK_TOKEN}级)+)(?:应急)?响应", norm)
            if declaration:
                order, order_ref = _rank_list(declaration), (location, index, raw)
            if order and re.search(r"以上[”」]?包括本数", norm):
                inclusive_ref = (location, index, raw)
            if table and re.match(r"^(?:[一二三四五六七八九十]+、|第.+章|附件)", norm):
                table = False
            if "（表格）" in location or table:
                yield from take()
                continue
            if re.search(r"(?:启动条件|响应条件|响应分级)(?:汇总|一览)?表$", norm):
                yield from take()
                issues.append(dict(location=location, reason="分级条件表须按原件逐行逐列核对"))
                table = True
                continue
            if re.match(r"^附件(?::|[1-9一二三四五六七八九十])", norm) and not re.search(r"[，,。；;]|^附件\d+中", norm):
                yield from take()
                headings.clear()
                group = ""
                attach = norm[:30]
                issues.append(dict(location=location, reason="附件的表格、职责和适用等级请核对原件"))
                continue
            if attach and not GROUP.fullmatch(line):
                if group:
                    paragraph.append((location, index, raw))
                continue
            if GROUP.fullmatch(line) and not re.search("工作组构成|专项工作组$", norm):
                yield from take()
                group = GROUP.fullmatch(line)[1]
                paragraph.append((location, index, raw))
                continue
            norm = norm.rstrip("。")
            cn = CN_HEADING.match(norm)
            numbered = re.match(r"^(\d+(?:\.\d+){0,5})\s+([1-5]级.+)$", normalize("NFKC", line)) or NUMBERED.fullmatch(norm)
            no, title, depth = "", norm.rstrip(":"), None
            if cn and len(cn[2]) <= 40 and not re.search("[，,。；;:]", cn[2].rstrip(":")):
                no, title = cn[1], cn[2].rstrip(":")
                depth = 2 if no.startswith("(") or no.endswith("节") else 1
            elif re.match(r"^\(\d{1,2}\)", title) and RANK_HEADING.fullmatch(title.split(")", 1)[1]):
                no, title = title.split(")", 1)
                no += ")"
                depth = 3
            elif RANK_HEADING.fullmatch(title):
                depth = 2
                numbered = None
            elif numbered and not re.search("[，,。；;:]", numbered[2].rstrip(":")):
                no, title = numbered[1], numbered[2].rstrip(":")
                depth = no.count(".") + 1
                # Both 6.1 Ⅰ级响应 and （一）一级响应 can restart with 1.启动条件.
                if depth == 1 and re.fullmatch(
                        "启动条件|响应条件|启动程序|响应启动|启动措施|响应措施|响应行动|工作要求|.*(?:防护措施|减排措施|减排要求)", title):
                    rank_depth = next((d for d in reversed(headings) if headings[d][2]), None)
                    if rank_depth:
                        depth, numbered = rank_depth + 1, None
            elif ACTION_HEADING.fullmatch(title):
                depth = 1 if re.search("结束|终止|善后|评估|恢复重建|后期", title) else 3
            if depth:
                yield from take()
                declared = RANK_HEADING.fullmatch(title) or re.fullmatch(
                    rf"启动({RANK_SERIES})(?:应急)?响应(?:条件|程序)?", title)
                ranks = _rank_list(declared) if declared else []
                for key in list(headings):
                    if key >= depth or numbered and headings[key][0][:1].isdigit() and not no.startswith(headings[key][0] + "."):
                        del headings[key]
                headings[depth] = no, title, ranks, (location, index, raw)
                group = ""
                continue
            if (not group and paragraph and
                    (" 段" in location or ITEM.match(line) or re.match(r"^\d{1,2}\.(?!\d)|^[（(][一二三四五六七八九十]+[）)]", line)
                     or paragraph[-1][2].rstrip().endswith(("。", "！", "？")))):
                yield from take()
            paragraph.append((location, index, raw))
    yield from take()


def general_topics(title, text, level):
    """Resolve explicit subheadings before interpreting words in the action itself."""
    prefix = re.split("[：:。]", re.sub(r"^\d+(?:\.\d+)*[.、 ]?", "", ITEM.sub("", text)), maxsplit=1)
    heading = prefix[0] if len(prefix) == 2 and (ACTION_HEADING.fullmatch(prefix[0])
              or re.search("响应(?:启动条件|终止|行动|程序)$", prefix[0])) else title
    if re.search("编制依据|制定依据|名词解释|术语定义|制定目的|适用范围|预案管理|编制目的|事件分级标准", heading):
        return []
    if RESPONSIBILITY.match(normalize("NFKC", text)):
        return ["command"]
    if level and re.search(r"(?:需要启动.{1,12}响应的其他情[形况]|符合以下条件之一|出现下列情况之一)", text):
        return ["criteria"]
    if re.search("启动条件|响应条件|启动标准|响应标准", heading):
        return ["criteria", "procedure"] if re.search("决定启动|报请.{1,25}启动", text) else ["criteria"]
    if re.search("总结评估|评估总结|善后|调查评估|恢复与?重建|征用补偿|工作总结|复盘", heading) or re.match("响应结束后", ITEM.sub("", text)):
        return ["end"]
    if re.search("响应终止|应急结束|响应结束|终止响应|结束响应|响应调整|响应终结|应急终止", heading):
        return ["end"]
    if re.search(r"(?:宣布|决定|批准|建议|同意|发布|应当|及时|或|可以|予以)(?:终止|解除|结束)"
                 r"(?:[^，。；]{1,10}级|防台风|防汛|抗旱|救助)?(?:应急)?响应(?!后)", text):
        return ["end"]
    if re.search("启动程序|响应启动|启动响应|响应程序|启动权限", heading) or re.search(
            "决定(?:并宣布)?启动|提出启动|批准启动|同意后启动|启动相应级别应急响应", text) or re.search(
            rf"启动(?:[省市州县区]级)?{RANK_SERIES}(?:应急)?响应(?!后|以来|期间|的条件|的其他|措施)", normalize("NFKC", text)):
        return ["procedure"]
    if re.search("领导小组|指挥部构成|指挥体系|应急体系|组织领导|工作专班|组织机构", title):
        return ["command"]
    if re.search("成员单位|工作组|各组职责|专家组构成|任务分工", title):
        return ["groups"]
    if re.search("信息报[送告]|信息通报|接报|首报|续报|终报|速报|值班报告|信息上报|灾情报送|灾情报告", heading):
        return ["report"]
    if (re.search("总体目标|工作原则|制定目的|适用范围|监督检查|制定依据|预案说明|预案管理|实施时间|工作要求|预防机制", heading)
            or re.search("流程图见附件", text)):
        return []
    if re.search("信息保障|设施装备保障|保障顺序", heading):
        return ["dispatch"]
    if re.search("响应措施|处置|处理|应对行动|启动措施|响应行动|应急行动|会商|研判|应急值守|应急通信保障|联合保障|预警行动|预警响应|应急准备|抢修|救援|疏散|避险", heading) or level:
        return ["workflow"]
    if re.search("首报|续报|接到.{0,8}报告|接报|上报|信息报送|向[^，。；]{2,30}(?:报送|报告)", text):
        return ["report"]
    if re.search("会商研判|组织会商|开展研判|应急处置|组织疏散|恢复重建|形成.{0,8}报告", text):
        return ["workflow"]
    return classify(title, text, level, "general")


def sections(pages, hazard, branch_headings=None):
    if branch_headings is None:
        branch_headings = {}
    heading, label, level, attach = "", "正文", "", ""
    paragraph, section_level, group = [], "", ""
    result = []
    # Some PDFs have plain numbered contents without leaders. The last repeated
    # chapter-one heading marks the start of the actual body.
    starts = [(loc, i) for loc, lines, _, _ in pages for i, raw in enumerate(lines, 1)
              if re.fullmatch(r"1[.、．]?\s*总\s*则", raw.strip())]
    skip_to = starts[-1] if len(starts) > 1 and any(re.fullmatch(r"目\s*录", line.strip())
                  for _, lines, _, _ in pages for line in lines) else None
    in_contents = False
    branch = ""
    branch_title = ""

    def flush():
        if paragraph:
            result.append((heading, label, attach, section_level, group, paragraph[:]))
            paragraph.clear()

    for location, lines, _, _ in pages:
        if "（表格）" in location:
            flush()
            continue
        for index, raw in enumerate(lines, 1):
            if skip_to:
                if (location, index) != skip_to:
                    continue
                skip_to = None
            raw = raw.strip()
            line = compact(raw)
            if not line or re.fullmatch(r"[-—\s]*\d+[-—\s]*", line):
                continue
            if re.fullmatch(r"目\s*录", line):
                in_contents = True
                continue
            if re.search(r"[.．…·]{3,}", line):
                in_contents = True
                continue
            normalized = normalize("NFKC", line)
            match = NUMBERED.fullmatch(normalized)
            if in_contents:
                if not (match and match[1] == "1" and re.match(r"总\s*则|总\s*体", match[2])):
                    continue
                in_contents = False
            attachment = re.match(r"^附\s*件\s*([1-9]\d?)\s*(?=$|[\u4e00-\u9fff：:\t ])", normalized)
            if attachment:
                flush()
                attach = f"附件{attachment[1]}"
                heading, label, level, section_level, group = "", normalized[attachment.end():].strip(), "", "", ""
                continue
            group_match = GROUP.fullmatch(line)
            if group_match and (attach or "工作组" in label or "指挥部" in label or "、" in line):
                flush()
                group = group_match[1]
                paragraph.append((location, index, raw))
                continue
            loose = LEVEL.match(normalized)
            if match and not attach and ('.' in match[1] or re.match(r"^(?:总则|综合保障|主要任务|组织|处置|响应|预防|应急|附则|监测|运行|地震|其他|后期|工作)", match[2])):
                flush()
                number, title = match.groups()
                if level and not number.startswith(level + "."):
                    level, section_level = "", ""
                declared = LEVEL.match(title)
                if declared:
                    level, section_level = number, LEVELS[declared[1]]
                heading, label, group = number, re.split(r"[。；]", title)[0], ""
                # Headings without body text never reach extract(). Keep the ancestry
                # independently of the displayed section, which is part of legacy IDs.
                if special_branch(label):
                    branch_headings[number] = label
                if branch and not number.startswith(branch + "."):
                    branch = branch_title = ""
                if re.search("预警行动|其他地震事件|地震谣传事件|临震应急|有感地震事件|毗邻地震事件", label):
                    branch, branch_title = number, label
                elif branch:
                    label = branch_title + " / " + label
                if "。" in title:
                    remainder = title.split("。", 1)[1]
                    if remainder:
                        paragraph.append((location, index, remainder))
                continue
            if loose and len(normalized) < 20 and not attach:
                flush()
                heading, label, section_level, group = "", normalized, LEVELS[loose[1]], ""
                continue
            if ITEM.match(line) or not group and re.match(r"^(?:[一二三四五六七八九十]{1,3}、)?[州县][^。；：]{1,40}[：:]", line):
                flush()
            if hazard == "earthquake" and section_level and re.match(r"^[一二三四五]级响应由", line):
                flush()
            paragraph.append((location, index, raw))
    flush()
    return result


def classify(title, value, level, hazard):
    if re.search("响应终止|应急结束|响应调整|启动条件调整|善后|响应终结", title):
        return ["end"]
    if "启动条件和程序" in title:
        return ["procedure"]
    if re.search("启动条件|响应条件", title):
        if re.search("报请|决定启动|提出启动", value):
            return ["procedure"] if not FIELD_THRESHOLD.search(value) else ["criteria", "procedure"]
        return ["criteria"]
    if hazard == "earthquake" and level and LEVEL.match(normalize("NFKC", title)) and "组织指挥" not in title:
        return ["procedure"] if re.match(r"^[一二三四五]级响应由", value) else ["criteria"]
    topics = []
    if re.search("设立.{0,12}指挥部|成立.{0,12}指挥部|组建.{0,12}指挥部|指挥长|坐镇|组织指挥|指挥层级|指挥关系", title + value):
        topics.append("command")
    if re.search("工作组|成员单位|组成|人员构成", title) or re.search("(?:下设|组建|成立|组成|增派).{0,32}(?:工作组|专家组)", value):
        topics.append("groups")
    if re.search("力量编成|力量调动|力量调度|力量驻配|扑救力量指挥关系|请求.{0,20}队伍.{0,14}支援|调遣|队伍集结|抢险救援力量|调动.{0,20}队伍|队伍保障|物资保障|装备保障|调派|调集|调拨|跨区域增援|增援准备|增派.{0,12}(队伍|飞机|装备)", title + value):
        topics.append("dispatch")
    if re.search("信息报[送告]|信息发布|发布信息|报送|报告制度|震情速报|新闻发布会", title + value):
        topics.append("report")
    if re.search("响应措施|处置|应急行动|救援|避险|抢险", title) or level and not topics:
        topics.append("workflow")
    return topics


def comparisons(value, bounded):
    """Return only explicit comparisons. Surrounding AND/OR stays in the original clause."""
    if not value:
        return []
    number = r"\d+(?:\.\d+)?"
    unit = r"公顷|小时|年一遇|座|人|米|天|起|支|吨|台|级"
    operators = {"超过": ">", "大于": ">", "小于": "<", "不少于": "≥", "不超过": "≤", "达到": "≥"}
    result = [
        {"operator": operators[m[1]], "number": m[2], "unit": m[3], "literal": m[0]}
        for m in re.finditer(rf"(不超过|不少于|超过|小于|大于|达到)\s*({number})\s*({unit})(?!\s*(?:以上|以下))", value)
    ]
    if bounded:
        result += [
            {"operator": "≥" if m[3] == "以上" else "<", "number": m[1], "unit": m[2], "literal": m[0]}
            for m in re.finditer(rf"({number})\s*({unit})\s*(以上|以下)", value)
        ]
    return result


def source_refs(lines):
    by_location = defaultdict(list)
    for loc, line, raw in lines:
        by_location[loc].append((line, raw))
    return [{"location": loc, "line": entries[0][0], "quote": "\n".join(raw for _, raw in entries)}
            for loc, entries in by_location.items()]


def assemble(grouped):
    return "".join(compact(raw) for _, _, raw in grouped)


def flood_table(pages):
    # A layout signature prevents assigning table text to the wrong response column.
    continuation = False
    for loc, lines, _, fragments in pages:
        text = "".join(lines)
        if "应急响应启动条件汇总表" in text and all(x + "级响应" in text for x in "一二三四"):
            start = [f for f in fragments if 78 <= f["y"] <= 80 and "气象台" in f["text"]]
            if len(start) != 4:
                continue
            rows = [("暴雨预警", 77, 92), ("江河洪水重现期", 92, 116), ("城市内涝", 116, 158), ("水库垮坝", 157, 181)]
            continuation = True
        elif continuation and all(x in text for x in ("堰塞", "堤防", "干旱", "其他")):
            start = [f for f in fragments if 32 <= f["y"] <= 37 and f["text"].startswith("出现按")]
            if len(start) != 4:
                continuation = False
                continue
            rows = [("堰塞湖", 30, 62), ("堤防溃决", 62, 82), ("干旱", 82, 99), ("其他", 99, 117)]
            continuation = False
        else:
            continue
        for category, top, bottom in rows:
            columns = ((57, 102), (102, 155), (155, 211), (211, 269))
            parts = [[f for f in fragments if left <= f["x"] < right and top <= f["y"] < bottom]
                     for left, right in columns]
            if not all(parts):
                continue
            for n, column in enumerate(parts):
                ordered = sorted(column, key=lambda f: (round(f["y"], 1), f["x"]))
                value = compact("".join(f["text"] for f in ordered))
                conflicts = re.search(r"(大于(\d+)年一遇)[（(](含\2年)[）)]", value)
                evidence = [{"location": loc, "line": None, "quote": value}]
                if conflicts:
                    evidence = [{"location": loc, "line": None, "quote": conflicts[i]} for i in (1, 3)]
                yield LEVELS[str(n + 1)], category, value, evidence, bool(conflicts)


def flag_direct_conflicts(items):
    groups = defaultdict(list)
    for item in items:
        if item["group"] and item["label"] == "组建要求" and item["level"]:
            groups[item["level"], item["group"]].append(item)
    for candidates in groups.values():
        fixed = [i for i in candidates if re.search("必设|应组建|必须组建|必须设立", i["value"] or "")]
        flexible = [i for i in candidates if re.search("视情|按需|根据需要", i["value"] or "")]
        if fixed and flexible:
            primary = fixed[0]
            primary["value"] = None
            primary["review"] = "条款冲突·待核"
            primary["sources"] = list({(ref["location"], ref["line"], ref["quote"]): ref
                                       for item in candidates for ref in item["sources"]}.values())
            redundant = {i["id"] for i in candidates if i is not primary}
            items[:] = [i for i in items if i["id"] not in redundant]


TEAM = re.compile(
    r"(?:国家)?综合性消防救援队伍|地方半专业（兼职）森林草原消防队伍|地方森林草原消防队伍|应急航空救援队伍|"
    r"民兵应急分队|解放军|武警部队|民兵|(?:相关)?社会应急力量|地方专业扑火队伍?|属地扑火力量|邻近力量|"
    r"阿坝军分区|武警阿坝支队|州消防救援支队|阿坝消防救援机动支队|州森林消防支队|地方综合应急救援队伍|"
    r"专业防汛抗旱抢险队伍|社会力量|专业抢险救援队伍|社会救援队伍|志愿者队伍|应急队伍|专业救援队伍|"
    r"消防救援队伍|抢险救援队伍|地震救援队伍|医疗救援队伍|航空救援力量|专业扑火力量")


def command_fields(value):
    for branch in re.finditer(r"((?:多地受灾特别严重时，)?[^，。；]{0,25}(?:组建|成立)前方(?:联合|分)指挥部)", value):
        yield "前方指挥机构及条件", branch[1]
    agency = re.search(r"(?:成立|设立|火场设)(?:临时指挥机构)?“?([^，。；”]{2,55}指挥部)(?:”|[，。；（])", value)
    if not agency:
        agency = re.match(r"((?:阿坝)?州[^，。；（]{2,18}指挥部)（以下简称", value)
    if not agency:
        agency = re.match(r"在(州[^，。；（]{2,18}指挥部)领导下", value)
    if agency and agency[1] not in ("前方分指挥部", "前方联合指挥部"):
        yield "指挥机构", agency[1]
    leader = re.search(r"(?:安排部署。)(.{2,25}?)(?:组织指挥全州|指挥全州|主持召开会商|召开会商)", value)
    if leader:
        yield "本级指挥或会商负责人", leader[1]
    for pattern in (r"(?<!副)指挥长由([^，。；]{1,50})担任",
                    r"^指挥长[：:]([^，。；：]{1,45}?)(?=副指挥长|。|$)",
                    r"由([^，。；]{1,42}?)(?:担任|任)指挥长",
                    r"(?:^|[，。；])([^，。；]{1,38}?)(?:担任|任)指挥长"):
        chief = re.search(pattern, value)
        if chief and not chief[1].startswith(("组织", "负责")):
            yield "指挥长", chief[1]
            break
    head = re.search(r"(?:^|[，。；])([^，。；]{1,32}?)任总指挥[，。；]", value)
    if head:
        yield "总指挥", head[1]


def forest_response_roles(number, value):
    if re.fullmatch(r"6\.3\.[1-4]\.1", number):
        decision = re.search(r"(州森防指指挥长|州森防指|州防灾减灾救灾委员会)决定启动", value)
        if decision:
            yield "启动决定主体", decision[1]
    if number == "6.3.1.2":
        office = re.search(r"州森防指办公室主任或委托的副主任", value)
        if office and "开展火情会商" in value:
            yield "火情会商组织人（视情）", office[0]
        if office and "赶赴火场" in value:
            yield "赴火场工作组带队人（按需）", office[0]
    if number == "6.3.2.2":
        if "指挥长召集指挥部有关成员单位" in value:
            yield "火情会商组织人", "州森防指指挥长"
        if "州森防指常务副指挥长带队" in value:
            yield "赴火场工作组带队人", "州森防指常务副指挥长"
    if number == "6.3.3.2":
        if "州森防指指挥长组织指挥部有关成员单位召开会议联合会商" in value:
            yield "火情会商组织人", "州森防指指挥长"
        if "州森防指指挥长带队" in value:
            yield "赴火场工作组带队人", "州森防指指挥长"
    if number == "6.3.4.2" and "指挥长或省委、省政府指定的负责同志统一指挥调度" in value:
        yield "统一指挥调度负责人", "州森防指指挥长或省委、省政府指定的负责同志"


def restricted(section, value):
    return bool(special_branch(section)
                or re.search(r"(?:[一二三四五1-5ⅠⅡⅢⅣⅤ]|I+|IV|V)\s*级(?:以上|以下)?(?:应急)?响应", value))


def extract(name, pages):
    hazard = detect_hazard(name, pages)
    detected_hazard = hazard
    items = []
    levels = set()
    issues = [{"location": loc, "reason": reason} for loc, _, reason, _ in pages if reason]
    seen = set()

    def add(level, topic, field, value, section, refs, group="", review="", identity="", inherited=False):
        key = (level, topic, field, section, group, identity or normalize("NFKC", value or "").strip())
        if key in seen:
            return
        seen.add(key)
        key_source = "\x1f".join(key if identity else (*key[:-1], refs[0]["location"], str(refs[0]["line"])))
        evidence = "\x1f".join(f"{r['location']}:{r['line']}:{r['quote']}" for r in refs)
        ident = hashlib.sha256((key_source if identity else key_source + "\x1f" + evidence).encode()).hexdigest()[:24]
        items.append(dict(id=ident, level=level, topic=topic, label=field, value=value,
                          section=section, group=group, review=review, sources=refs,
                          inherited=inherited, important=bool(topic == "criteria" and value and FIELD_THRESHOLD.search(value))))

    bounded = any("以上、以内包括本数，以下不包括本数" in "".join(lines) for _, lines, _, _ in pages)
    templates = {}
    formation_basis = []
    group_action = {}
    common_command = {}
    dispatch = []
    forest_level_one = None
    branch_headings = {}

    def parent_heading(section):
        number = section.partition(" ")[0]
        while "." in number:
            number = number.rsplit(".", 1)[0]
            if number in branch_headings:
                return branch_headings[number]
        return ""

    # Retain the parent heading separately: altering section changes legacy IDs and dispatch eligibility.
    earthquake_branches = branch_headings
    specialized = sections(pages, hazard, branch_headings) if hazard != "general" else []
    # A recognizable hazard does not guarantee the local plan's section numbering.
    if hazard != "general" and not any(record[3] for record in specialized) and any(
            re.match(r"^[一二三四五六七八九十]+、\s*(?:应急流程|响应分级|应急响应)", line.strip())
            or re.search(r"[ⅠⅡⅢⅣⅤ一二三四五IV]级(?:应急)?响应", line)
            or declared_ranks(line)
            for _, rows, _, _ in pages for line in rows):
        hazard = "general"
    blocks = (general_sections(pages, issues) if hazard == "general" else
              ((*record, [], []) for record in specialized))
    for no, title, attach, level, group, lines, ranks, headers in blocks:
        if hazard == "earthquake" and not attach and re.search("临震应急|有感地震事件|地震谣传事件|毗邻地震事件", title):
            earthquake_branches.setdefault(".".join(no.split(".")[:2]), title)
        if level:
            levels.add(level)
        value = assemble(lines)
        refs = source_refs(lines)
        for header in headers:
            refs.extend(source_refs([header]))
        section = " ".join(filter(None, (attach, no, title)))
        if not value or len(value) < (3 if hazard == "general" else 6):
            continue
        if hazard == "general" and not attach and not group:
            declared = declared_ranks(value)
            # A paragraph can assign different ranks to different decision makers.
            for decision in re.finditer(rf"启动({RANK_SERIES})(?:应急)?响应由[^。;]{{1,35}}?决定", normalize("NFKC", value)):
                declared.extend(_rank_list(decision))
            if declared:
                levels.update(declared)
                add("", "command", "响应分级原文", value, section, refs,
                    review="仅列原文响应等级，各级决定权限和适用范围须另核")
        if hazard == "forest" and level == "Ⅰ级" and "设州森防指前线指挥部" in value and "下设" in value:
            forest_level_one = (section, value, refs)
        if (hazard == "forest" and attach == "附件1" and "根据需要设立" in value
                or hazard == "flood" and "成立专项工作组" in value
                or hazard == "earthquake" and "前方指挥部下设" in value):
            formation_basis = refs
        if level and (value.startswith(("（3）专项工作组", "(3)专项工作组"))
                      or "根据需要及时派出工作组" in value or "各工作组迅速到位" in value):
            group_action[level] = (value, section, refs)
        if group:
            if not level and (hazard == "general" or hazard == "forest" and attach == "附件1"
                              or hazard == "earthquake" and title == "前方指挥部"
                              or hazard == "flood" and title == "专项工作组"):
                templates.setdefault(group, (section, source_refs(lines[:1])))
            definition = GROUP.fullmatch(compact(lines[0][2]))
            body = assemble(lines[1:]) if definition else value
            role, marker, duty = body.replace("工作职责：", "主要职责：", 1).partition("主要职责：")
            if not marker:
                role, marker, duty = body.partition("主要职责:")
            add(level, "groups", "工作组原文", value, section, refs, group)
            if role:
                lead = re.match(r"^由(.{1,90}?)(共同牵头|负责组建|牵头|组成)[，。]", role)
                if role.startswith("牵头单位："):
                    for field, names in re.findall(r"(牵头单位|成员单位)：([^。]+)", role):
                        for unit in names.split("、"):
                            add(level, "groups", "牵头" if field == "牵头单位" else "参加单位",
                                unit, section, refs, group, identity=unit)
                elif lead:
                    for unit in lead[1].split("、"):
                        add(level, "groups", lead[2], unit, section, refs, group, identity=unit)
                    participants = re.sub(r"等部门[（(]单位[）)]|(?:参加|协助)$", "", role[lead.end():].rstrip("。"))
                    for unit in re.split(r"[、，]", participants):
                        if unit.strip():
                            add(level, "groups", "参加单位", unit.strip(), section, refs, group, identity=unit.strip())
                else:
                    add(level, "groups", "组成与组建", role, section, refs, group)
            if duty:
                add(level, "groups", "工作组职责", duty, section, refs, group)
                for unit in re.finditer(r"(?:^|。)([^，；：。]{2,30}(?:局|办|支队|委|部))负责([^。]+)", duty):
                    add(level, "groups", unit[1], unit[2], section, refs, group)
            if definition and definition[2]:
                mode = definition[2]
                if re.search("按需|视情|根据需要", mode):
                    mode = "按需"
                elif re.search("必设|必须组建|应组建", mode):
                    mode = "必设"
                add(level, "groups", "组建要求", mode, section, refs, group)
            continue
        if hazard == "general" and re.search("职责|成员单位|任务分工", title):
            role = re.match(r"^([^，。；：:]{2,32})[：:]([^。].+)", ITEM.sub("", value))
            if role:
                add(level, "groups", role[1], role[2], section, refs, "成员单位职责")
                continue
        unit = re.match(r"^(?:[一二三四五六七八九十]{1,3}、)?([^，；。:：]{2,45})[：:](负责|牵头|承担|配合|参与|组织|指导)", value)
        if unit and ((hazard == "flood" and attach == "附件2") or (hazard == "earthquake" and attach == "附件5")):
            add(level, "groups", unit[1], value[unit.start(2):], section, refs, "成员单位职责")
            continue
        if hazard == "earthquake" and attach == "附件1":
            for loc, index, raw in lines:
                for cell in raw.split("\t"):
                    candidate = cell.strip()
                    if re.fullmatch(r"[\u4e00-\u9fff]{2,12}组", candidate):
                        add("", "groups", "工作组", candidate, section, source_refs([(loc, index, raw)]),
                            candidate, "组织图上下级归属请核对原件")
        if hazard == "flood" and attach == "附件5":
            continue
        if attach and len(value) > 2500:
            issues.append({"location": refs[0]["location"], "reason": f"{attach}较长或包含表图，请对照原件核实结构"})
        if not attach:
            if hazard == "forest" and level:
                for label, text in forest_response_roles(no, value):
                    topic = "procedure" if label == "启动决定主体" else "command"
                    add(level, topic, label, text, section, refs, identity=label)
            for label, text in command_fields(value):
                if level:
                    if hazard == "forest" and no == "6.3.4.2" and label == "指挥长":
                        label = "州级前指指挥长"
                    add(level, "command", label, text, section, refs, identity=text)
                elif label in ("指挥机构", "指挥长") and not re.search("响应|属地|县级|前线", title + text):
                    if hazard == "forest":
                        if no == "3.1":
                            add("", "command", "州森防指常设" + ("机构" if label == "指挥机构" else label),
                                text, section, refs, identity=label)
                    else:
                        common_command.setdefault(label, (text, section, refs))
        topics = general_topics(title, value, level) if hazard == "general" else classify(title, value, level, hazard)
        for topic in topics:
            if topic == "dispatch" and not attach:
                dispatch.append((level, section, value, refs))
                continue
            review = ""
            if topic in ("workflow", "dispatch") and not level and (attach or restricted(section, value)):
                review = "专项分支或预警，适用范围待核"
            if attach and any("\t" in ref["quote"] for ref in refs):
                review = "表格或流程图文字，行列关系待核"
            if hazard == "general" and topic in ("workflow", "procedure", "report", "end"):
                review = review or "通用措施需核实适用条件及权限"
            count = len(items)
            add(level, topic, TOPICS[topic], value, section, refs, review=review)
            if hazard == "general" and detected_hazard != hazard and len(items) > count:
                items[-1]["generalFallback"] = True
            if len(ranks) > 1 and len(items) > count:
                items[-1]["sharedLevels"] = ranks
    if hazard == "flood":
        count = 0
        for level, category, value, refs, conflict in flood_table(pages):
            levels.add(level)
            add(level, "criteria", category, None if conflict else value, "附件5 启动条件汇总表", refs,
                review="条款冲突·待核" if conflict else "", identity=category)
            count += 1
        if count < 32 and any("启动条件汇总表" in "".join(page[1]) for page in pages):
            issues.append({"location": "启动条件汇总表", "reason": "无法完整定位表格行列，未确定的条件请对照原件"})
    for level in sorted(levels):
        for label, (text, section, refs) in common_command.items():
            if not any(i["level"] == level and i["label"] == label for i in items):
                add(level, "command", label, text, section, refs, inherited=True)
        for group, (template, group_refs) in templates.items():
            requirement, review, section = None, "原文未明确组建要求，待核", template
            refs = formation_basis + group_refs
            if hazard == "forest" and level == "Ⅰ级" and forest_level_one:
                header, value, evidence = forest_level_one
                listed = value.split("下设", 1)[-1].split("等工作组", 1)[0]
                if group.removesuffix("组") in listed:
                    requirement = "按需" if re.search("视情|按需", group_refs[0]["quote"]) else "必设"
                    section, refs, review = header + " / " + template, evidence + group_refs, ""
            elif hazard == "general":
                explicit = next((i for i in items if i["group"] == group and i["label"] == "组建要求"
                                 and not i["level"] and i["value"] in ("必设", "按需")), None)
                if explicit:
                    requirement, review, refs = explicit["value"], "", explicit["sources"]
            elif formation_basis:
                if hazard == "flood":
                    action, scope_section, scope_refs = group_action.get(level, ("", "", []))
                    refs = scope_refs + refs
                    section = " / ".join(filter(None, (scope_section, template)))
                    if group == "其他工作组" or "视情启动部分" in action or "根据需要及时派出" in action:
                        requirement = "按需"
                    elif "按职责全力开展" in action and (group.removesuffix("组") in action
                            or group in ("通信电力保障组", "交通保障组") and "通信电力交通保障" in action):
                        requirement = "必设"
                else:
                    requirement = "按需"
                if requirement:
                    review = ""
            add(level, "groups", "组建要求", requirement, section, refs, group, review,
                identity=group, inherited=not (hazard == "forest" and level == "Ⅰ级"))
    for scope, section, value, refs in dispatch:
        # A branch explicitly limited to another response or hazard is not a shared instruction.
        shared = not scope and not restricted(section, value) and not special_branch(section, hazard, parent_heading(section))
        review = "专项分支或预警，适用范围待核" if not scope and not shared else ""
        if hazard == "general":
            shared = False
            review = review or "通用措施需核实适用条件及权限"
        for target in (sorted(levels) if shared and levels else [scope]):
            label = "保障顺序" if hazard == "general" and "保障顺序" in section else "力量内容"
            add(target, "dispatch", label, value, section, refs, inherited=bool(target and not scope), review=review)
            for team in dict.fromkeys(TEAM.findall(value)):
                add(target, "dispatch", "队伍类型", team, section, refs, inherited=bool(target and not scope),
                    identity=team, review=review)
    for level in levels:
        branches = [i for i in items if i["level"] == level and i["label"] == "前方指挥机构及条件"
                    and "前方联合指挥部" in i["value"]]
        if len({bool(re.search("视情|必要时", i["value"])) for i in branches}) > 1:
            for item in items:
                if (item["level"] == level and item["topic"] in ("workflow", "dispatch")
                        and "前方联合指挥部" in (item["value"] or "")):
                    item["review"] = "涉及前方指挥机构冲突，待核"
            branches[0].update(value=None, review="条款冲突·待核", sources=[r for i in branches for r in i["sources"]])
            items[:] = [i for i in items if i not in branches[1:]]
    flag_direct_conflicts(items)
    if hazard == "general" and levels and any(
            re.search(r"(?:上级|国家|省级|下级|市级|县级|预警).{0,15}(?:启动|响应)", i["value"] or "") for i in items):
        issues.append({"location": "响应分级", "reason": "存在联动或预警表述，需区分本级与上下级响应，逐级核实权限"})
    if not levels:
        issues.append({"location": "全文", "reason": "未可靠识别响应等级，请核对原件"})
    for item in items:
        if item["topic"] in ("workflow", "dispatch", "report", "end", "criteria", "procedure", "command"):
            parent = parent_heading(item["section"])
            if parent and parent not in item["section"]:
                item["branchHeading"] = parent
            if special_branch(item["section"], hazard, parent):
                item["dispatchAllowed"] = False
        if item["topic"] in ("criteria", "dispatch"):
            item["comparisons"] = comparisons(item["value"], bounded)
    return detected_hazard, sorted(levels, key=lambda l: list(LEVELS.values()).index(l)), items, issues
