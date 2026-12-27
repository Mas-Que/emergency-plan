"""Read-only lines of evidence. Neither a rank reference nor organizing response grants approval."""
import re

from plan_profile import MUNICIPALITY, clean, text_spans
from rules import RANK_SERIES, LEVELS, RANK_TOKEN, declared_ranks

RANKS = re.compile(rf"(?<![IVX0-9十])({RANK_SERIES})(?:防汛抗旱|防汛|抗旱|救助|防台风?|通信保障|地质灾害|风暴潮)?(?:应急)?响应")
PROGRAMME = re.compile(rf"(?<![IVX0-9十])({RANK_SERIES})应急工作程序")
UNIT = r"(?:中华人民共和国|事发地|当地|本)?(?:国家|国务院|自治区|省|市州|城市|市|州|县|区|乡镇|镇|乡|街道|社区|村|学校|校|公司|单位|企业|本级|上级|下级)"
ACTOR = (rf"{UNIT}(?:级)?(?:\([区县市]\))?(?:(?:人民)?政府|办事处|(?:(?!(?:报请|提请|提出|建议|请求|申请|接到|收到|指导|报告|通知|责成|会同))[一-龥]){{0,17}}?"
         r"(?:主要领导同志|主要领导|指挥机构|指挥部办公室|指挥部|指挥中心|指挥长|总指挥|副指挥|指挥|秘书长|委员会|副主任|书记|负责人|组长|领导小组|应急委|防指办|防指|森防指|防办|局|厅|委|主任|校长)|级|层面)")
LEAD = re.compile(rf"({ACTOR}|国务院|办事处主任)(?:\([^,;。()]{{1,22}}\))?(?:负责|宣布|应当|应|立即|分别|组织|共同|直接|按程序|可|及时|研究|决定后?|批准后?|同意后?|并|自行|同步|根据实际情况|启动){{0,6}}"
                  r"启动(?:本级|[省市州县区镇乡]级|相应的?|相关应急预案的)?(?:防汛防台|防汛|抗旱|救助|防台风?)?$")
FOLLOW = re.compile(rf"^(?:的?启动)?,?(?:原则上|一般)?(?:由|经)({UNIT}[^,;。]{{0,34}}?)"
                    r"(决定|批准|同意|负责(?!同志|人|领导)|组织实施|组织应对|组织处置|统筹|成立|启动|宣布|建议|提请|报请|指挥调度|担任总指挥)([^,;。]{0,24})")
OTHER_RANK = re.compile(r"(?:VI{1,3}|IX|[六七八九十6-9]|[1-9]\d+)级(?:[、,和及或一二三四五六七八九十IVX1-9级]*)(?:应急)?响应")
NAMED_TIER = re.compile(r"(本级|上级|下级|国家(?:级|层面)?|街道(?:级)?|村级|乡镇级|[省市州县区乡镇]级)(?:防汛抗旱|防汛|抗旱|救助|防台风?|通信保障|地质灾害|风暴潮)?$")
SUBJECT = re.compile(r"(国家层面|国务院|国家级|国家|本级|上级|下级|[本我](?:省|市|州|县|区|镇|乡|街道|村|社区|公司|企业|单位|校)|"
                     r"[省市州县区乡镇村]级|街道级|乡镇级|[省市州县区]|[一-龥]{0,7}(?:镇|街道|乡))"
                     r"(?:层面)?(?:防汛抗旱|防汛|抗旱|救助|防台风?|通信保障|地质灾害|风暴潮|自然灾害救助|突发事件|生产安全事故|地震灾害|地震|气象灾害|突发环境事件)?(?:应急)?响应")
TIERS = {"设区市":"市级", "地级市":"市级", "县级市":"县级", "公司":"单位级", "单位":"单位级", "企业":"单位级", "党中央":"国家级", "中共中央":"国家级", "城市":"市级", "地(市)":"市级", "农业农村部":"国家级", "农业部":"国家级", "办事处主任":"乡镇级", "省":"省级", "州":"州级", "市":"市级", "县":"县级", "区":"县级", "自治区":"省级",
         "国家":"国家级", "国务院":"国家级", "乡镇":"乡镇级", "乡":"乡镇级", "镇":"乡镇级",
         "街道":"乡镇级", "社区":"村社级", "村":"村社级", "校":"单位级", "学校":"单位级"}
PROPOSAL = re.compile("建议|提请|拟启动|请求|报请|提出|督促|指导|要求|协助|配合|申请|请示|酌情|视情|必要时|拟由|商请")
DECLARATION = re.compile(r"(?:应急)?响应(?:等级|级别|层级|行动|及响应措施工作)?[^。;]{0,46}?(?:分为|分成|设为|划分为|分设|设置|设定|设)([^。;]{1,90})")
COUNT = re.compile(r"[一二三四五六七八九十1-9]个?(?:档|层次|级别|等级|级)")
NAMED = re.compile(r"(?:特别重大|重大|较大|一般|加强|常规|基本|扩大|紧急|正常|初级|中级|高级|[红橙黄蓝]色)(?:应急)?(?:响应)?")
UNRESOLVED = re.compile(r"未(?:经|获|得到|取得)[^,;。]{1,28}(?:同意|批准|授权|签发|决定|许可)|(?:是否|能否)(?:需要|应当|可以)?启动|报告[^,;。]{1,26}(?:批准|决定|同意)启动")
NEGATIVE = re.compile(r"(?:未|不|不得|不能|不应|不宜|不再|无需|暂缓|暂不|不予|不建议)(?:直接|自行)?(?:决定|批准|同意)?启动")
# Approval chains have separate proposal, examination and signature roles.
CHAIN = re.compile(rf"(报请|报|由|经)({ACTOR})(?:\([^,;。()]{{1,22}}\))?(?:研究|审查)?(审核|批准|同意|签发|审定|决定)")
# Only align two equally long, explicitly paired lists. Do not infer individual approval powers.
PARALLEL = re.compile(
    r"分别由((?:[一-龥()]{1,12}[、,和及]){1,4}(?:国家级|省级|地\(市\)|市级|州级|区级|县级|乡镇级))"
    r"[^,;。]{0,24}(?:领导小组|指挥部|政府|指挥机构)决定启动[^,;。]{0,24}$")
AREA_UNIT = r"(?:事发地|当地)?(?:设区市|地级市|县级市|省|市|州|县|区|乡镇|乡|镇)(?:级)?(?:(?:人民)?政府)?"
AREA_PAIR = re.compile(rf"({AREA_UNIT}(?:或|、|和){AREA_UNIT})(分别)?(?:决定)?启动$")
SIGN = re.compile(rf"(报请|报|由|经)({ACTOR}|[省市州县区乡镇]长|(?:领导小组|指挥部)(?:副?组长|指挥长))签发启动$")
REQUEST = re.compile(rf"报请({ACTOR})(?:研究)?(?:决定|批准|同意)(?:后)?启动$")
SIGNED_BY = re.compile(r"^,?由([^,;。]{2,36}?)签发启动(?:命令|通知)?(?=[,;。]|$)")
ISSUED_RANK = re.compile(rf"(?:由|经)({ACTOR})签发$")
EVENT_LINK = re.compile(rf"以({ACTOR})启动(?:防汛|抗旱|台风|防台风?|山洪|暴雨|高温|地震|救助)"
                        rf"({RANK_SERIES})(?:时|后)?(?:分别)?对应[^;。]{{1,40}}事件")
LIMIT = 320


def relation(subject, home):
    if not home or not subject:
        return "待核"
    if subject.startswith(("上级", "下级")):
        return "其他层级"
    if subject == "本级":
        return "本级"
    office = re.fullmatch(r"(?:应急)?指挥部办公室\((.+)\)",subject)
    if office:
        subject=office[1]
    name = re.sub(r"^(?:事发地|当地|本|我|担任[^,;。]{2,25}的)", "", subject)
    if name.endswith(("镇", "乡", "街道")):
        return "本级" if home == "乡镇级" else "其他层级"
    joint = re.split(r"、|和|或|与|会同",name)
    jurisdictions = {next((v for u,v in TIERS.items() if role.startswith(u)),"") for role in joint}
    if len(jurisdictions - {""})>1:
        return "待核"
    unit = next((u for u in TIERS if name.startswith(u)), "")
    if not unit or name.startswith(("县市", "市县", "各级")):
        return "待核"
    tier = TIERS[unit]
    return "本级" if tier == home or {tier, home} == {"州级", "市级"} else "其他层级"


def _declared(text):
    source = re.sub(r"预警(?:应急)?响应", "预警", text)
    if "响应" not in source:
        return None
    if re.search(r"(?:应急)?响应(?:机制|工作)?(?:不设|不分|不划分|不区分)(?:响应)?(?:等级|级别|级)", source):
        return "明确不分级", []
    reverse = re.search(rf"(?:设定|设置|分为)({RANK_SERIES})[一二三四五1-5]个(?:应急)?响应(?:级别|等级)", source)
    if reverse:
        return "分级表述", list(dict.fromkeys(LEVELS[t] for t in re.findall(RANK_TOKEN,reverse[1])))
    m = DECLARATION.search(source)
    if not m:
        if re.search(r"(?:设|分为|设置)[一二三四五1-5]个?(?:应急)?响应(?:等级|级别)|分[一二三四五1-5]级进行(?:应急)?响应", source):
            return "仅列级数", []
        return None
    tail = m[1].split("预警")[0]
    if re.search(r"事件(?:分级|级别)|事故(?:分级|级别)|预警", source[m.start():m.start(1)]):
        return None
    if re.search(r"(?:VI{1,3}|IX|[六七八九十6-9]|[1-9]\d+)级(?!别)", tail.split("。")[0]):
        return "超出常规等级", []
    if re.match(r"[一二三四五1-5]级,[一二三四五1-5]级(?:应急)?响应(?:级别)?(?:最[高低]|为最[高低])", tail):
        return "仅列级数", []
    if re.match(rf"{RANK_TOKEN}级?(?:至|到|[-~—]){RANK_TOKEN}级", tail):
        return "等级区间待核", []
    enumerated = re.match(rf"(?:[一二三四五1-5]个?(?:等级|级别|级))?\(({RANK_SERIES})\)", tail)
    if enumerated:
        return "分级表述", list(dict.fromkeys(LEVELS[t] for t in re.findall(RANK_TOKEN,enumerated[1])))
    ranks = declared_ranks(source[m.start():])
    if not ranks:
        tokens = re.findall(rf"(?<![\dIV])({RANK_TOKEN})级(?!别)", tail)
        if len(set(tokens)) >= 2:
            ranks = [LEVELS[r] for r in dict.fromkeys(tokens)]
        else:
            series = re.match(rf"[:，,]?({RANK_TOKEN}(?:[、,和及]{RANK_TOKEN})+)[一二三四五1-5]个?级", tail)
            if series:
                ranks = [LEVELS[r] for r in re.findall(RANK_TOKEN, series[1])]
    if ranks:
        return "分级表述", list(dict.fromkeys(ranks))
    if len(set(NAMED.findall(tail))) >= 2:
        return "具名响应", []
    if COUNT.match(tail) or re.match(r"[:，,]"+COUNT.pattern, tail):
        return "仅列级数", []
    return None


def _lead_subject(before):
    """Keep all named parties, appointment qualifiers and office restrictions for a decision."""
    text = before.string
    prefix = re.search(rf"((?:(?:{ACTOR}|党中央|中共中央|国务院)(?:、|和|或|与|会同)){{1,3}}|担任[^,;。]{{2,25}}的)$",
                       text[:before.start(1)])
    qualifier = re.match(r"\([^,;。()]{1,22}\)", text[before.end(1):])
    return (prefix[0] if prefix else "") + before[1] + (qualifier[0] if qualifier else "")


def _association(left, right):
    clause = left.rsplit(",",1)[-1]
    before, after = LEAD.search(re.split(r"接到|获悉|收到|转发",clause)[-1]), FOLLOW.match(right)
    lead = before or NAMED_TIER.search(left)
    if re.search(r"预警(?:信号)?(?:对应|对应启动|对应于|联动|[-—]+)$", clause):
        return "", "预警与响应对应"
    if re.search(r"预警(?:响应)?$|风险预警$", left) or right.startswith("预警"):
        return "", "预警线索"
    if re.match(r"^(?:由|经)?[^,;。]{1,26}(?:同意|批准|决定)(?:,再?报请?[^,;。]{1,28}(?:同意|批准|决定))?后?(?:中止|终止|解除|结束)", right):
        return "", "终止线索"
    if re.match(r"^(?:经|由)[^,;。]{1,26}(?:审核|同意),再?报请?[^,;。]{1,28}(?:同意|批准|决定)后?启动",right):
        return "", "建议或请示"
    if (re.search(r"(?:终止|解除|结束)(?:[一-龥]{0,16})$", clause)
            or re.match(r"(?:的)?(?:终止|解除|结束)|的[^,;。]{1,16}(?:终止|解除|结束)", right)):
        return "", "终止线索"
    if re.match("条件|的条件|标准|的情形",right):
        return "", "条件提及"
    if NEGATIVE.search(clause) or re.match(r"不(?:得|予|再)?启动", right):
        return "", "否定或暂缓"
    if UNRESOLVED.search(left) or UNRESOLVED.search(right[:45].split(",")[0]):
        return "", "授权待核"
    if PROPOSAL.search(clause) or re.match(r"(?:的?建议|建议|由[^,;。]{1,20}建议)", right):
        return "", "建议或请示"
    if re.match(r"的?,(?:按程序)?报请?.{1,23}(?:同意|批准|审定)(?:决定)?(?:后)?启动|由[^,;。]{1,40}研判后,报请", right):
        return "", "建议或请示"
    if (not right.startswith(("后","时","期间","的通知")) and
            (office := re.search(rf"(?:^|[,:])(?:由)?((?:应急)?指挥部办公室\((?:[省市州县区]应急管理局|[省市州县区]政府办公室)\))启动$",left))):
        return office[1], "启动动作"
    if not right.startswith(("后","时","期间","的通知")) and (mandate := re.fullmatch(rf"以({ACTOR})名义启动",clause)):
        return mandate[1], "名义启动"
    if not lead and clause.endswith("启动"):
        command = re.match(rf"^(?:时|后),由?({ACTOR})(?:迅速|立即|及时)?成立[^,;。]{{0,20}}(?:指挥部|领导小组)", right)
        if command:
            return command[1], "组织实施"
    if re.match("后|以来|期间|时|启动后|的?通知", right):
        if lead and not before and re.search(r"启动(?:本级|[省市州县区镇乡]级)$", left):
            return lead[1], "明确层级"
        return (lead[1] if lead else ""), "联动前提"
    if generic := re.match(r"^,?由((?:应急)?领导小组(?:办公室)?|指挥部(?:办公室)?)(?:负责)?组织实施",right):
        return generic[1], "组织实施"
    if after:
        actor, verb, tail = after.groups()
        if re.search("终止|解除|结束", verb+tail):
            return actor, "终止线索"
        if NEGATIVE.search(actor+verb+tail):
            return "", "否定或暂缓"
        if PROPOSAL.search(actor+verb+tail):
            return "", "建议或请示"
        if re.search("向|报送|通知|会同|负责(?!同志|人|领导)|组织|审核|上报|报告|经由|协调|接到|收到|签发|响应|启动", actor):
            return "", "主体待核"
        if verb in ("决定","批准","同意") and re.match(r"^(?:后?启动|实施|执行|$)", tail):
            return actor, "决定或批准"
        if verb == "成立" and re.search("指挥部|领导小组|指挥机构", tail):
            return actor, "组织实施"
        if verb in ("组织实施","组织应对","组织处置","指挥调度","担任总指挥") or (
                verb in ("负责","统筹") and re.match(r"^(?:领导组织应对|应对工作|组织实施|组织应对|组织处置|实施|指挥|启动|$)", tail)):
            return actor, "组织实施"
        if verb == "启动" or verb == "宣布" and tail.startswith("启动"):
            return actor, "启动动作"
        return "", "职责待核"
    if lead:
        name = _lead_subject(before) if before else lead[1]
        if re.search(r"(?:省|市|县|区|镇|乡)、$", left[:-len(lead[0])]) or re.search(
                r"会同|报请|建议|提请|督促|指导|协助|启动|响应|上报|报送|同时|协调|要求|通知|向", lead[1]):
            return "", "主体待核"
        if before and re.search("决定|批准|同意", before[0]):
            return name, "决定或批准"
        return name, "启动动作" if before else "明确层级"
    return "", "正文等级"


# Headings are usable only with the next paragraph, never across pages or skipped rows.
HEADING = re.compile(rf"(?:[^,。;:()《》]{{0,54}}?应急响应\(({RANK_SERIES})\)|(?:\d{{1,2}}(?:\.\d{{1,2}})*[、.]?)?({RANK_SERIES})(?:应急)?响应)[:：]?$")
DIRECT = re.compile(rf"(?:^|[,:])由?({ACTOR})(?:迅速|立即|及时|直接|决定|批准|宣布){{0,3}}启动(?:本预案|应急响应)(?=[,;。]|$)")
SHORT = re.compile(r"(?:设立|成立|组建|建立)([一-龥]{2,36}(?:领导小组|指挥部))\(以下简称[“「]?([^”」,;。()]{2,12})[”」]?\)")


def _definitions(spans, profile):
    """Only resolve an unambiguous, explicitly introduced agency for a verified plan owner."""
    city = profile.get("cityReference",{})
    owner = city["name"] if city and city["tier"]==profile["tier"] else ""
    if profile.get("tierBasis")=="办事处辖区线索":
        owner = profile["title"].split("办事处",1)[0]+"办事处"
    if not owner:
        return {}
    found = {}
    for i,(loc,line,end,raw) in enumerate(spans):
        if "简称" not in raw:
            continue
        for m in SHORT.finditer(clean(raw)):
            if (m[2] in found or not m[1].startswith(owner)
                    or re.search(r"县|区|乡|镇|街道|村委会|社区|学校|公司",m[1][len(owner):])):
                found[m[2]] = None
            else:
                found[m[2]] = (i, dict(location=loc,line=line,endLine=end,quote=raw,name=m[1]))
    return {k:v for k,v in found.items() if v}


def _alias_for(subject, definitions, index):
    for alias, (introduced, ref) in definitions.items():
        if introduced<index and re.fullmatch(
                re.escape(alias)+r"(?:(?:常务)?副?(?:组长|指挥长|指挥|主任))?(?:\([^,;。()]{1,22}\))?",subject):
            return ref
    return None


def _previous_heading(previous, loc, line, text):
    prior, start, end, raw = previous
    if prior != loc or line != end+1:
        before, after = re.fullmatch(r"网页第 (\d+) 段",prior), re.fullmatch(r"网页第 (\d+) 段",loc)
        if not (before and after and int(before[1])+1 == int(after[1])):
            return None
    header = clean(raw)
    if len(header)>90 or re.search("预警|等级|目录|附件|事件分级|级别|参考|程序",header):
        return None
    rank = HEADING.fullmatch(header)
    if rank and not UNRESOLVED.search(text) and (start_action := DIRECT.search(text.split("。",1)[0])):
        ranks = list(dict.fromkeys(LEVELS[t] for t in re.findall(RANK_TOKEN,rank[1] or rank[2])))
        return start_action[1], ranks, dict(location=prior,line=start,endLine=end,quote=raw)
    return None


def review_scope(pages, result):
    meta = result["metadata"]
    profile = result.get("planProfile", {})
    home = profile.get("tier", meta["planLevel"])
    if (profile.get("tierAlternatives")==["市级","县级"]
            or profile.get("cityReference",{}).get("tier") == home and home in ("县级","省级")
            or MUNICIPALITY.match(profile.get("title", meta["planName"])) and home == "省级"):
        home = "市级"
    clues, signals, forms = [], [], set()
    seen = set()
    spans = list(text_spans(pages))
    definitions = _definitions(spans,profile)
    for i, (loc, number, end_line, raw) in enumerate(spans):
        if i and "启动" in raw and len(seen)<LIMIT:
            heading = _previous_heading(spans[i-1],loc,number,clean(raw))
            if heading:
                actor, ranks, evidence = heading
                side = relation(actor,home)
                seen.add((loc,number,actor,tuple(ranks),"标题与启动条款"))
                target = clues if side != "待核" else signals
                target.append(dict(subject=actor,levels=ranks,kind="标题与启动条款",relation=side,heading=evidence,
                                   location=loc,line=number,endLine=end_line,quote=raw))
                forms.add("graded")
        if not re.search(r"响应|预警|分级|事件分为|事故分为|个等级|对应|应急工作程序", clean(raw)) or re.search(r"[…·.]{3,}", raw):
            continue
        for excerpt in re.split("[。；;]", raw):
            # Keep chapter numbers separate from a following rank after layout spaces are removed.
            text = clean(re.sub(r"^\s*\d{1,2}(?:[.．]\d{1,2})+\s+(?=[ⅠⅡⅢⅣⅤⅥIV一二三四五1-5])", "", excerpt))
            if not text or len(text) > 1400:
                continue
            matches = []
            if re.search(r"预警(?:信号|标准|级别|等级|响应)?(?:划分为|分为|由高到低|分[一二三四]级)", text):
                matches.append(("", [], "预警线索"))
            if re.search(r"(?:事件|事故|灾害|险情|灾情)(?:等级|级别)?(?:划分为|分为|分级)", text):
                matches.append(("", [], "事件分级"))
            if link := EVENT_LINK.search(text):
                matches.append((link[1], list(dict.fromkeys(LEVELS[t] for t in re.findall(RANK_TOKEN,link[2]))),
                                "启动与事件对应"))
            if declaration := _declared(text):
                kind, ranks = declaration
                subject = SUBJECT.search(text)
                unit = re.sub(r"^(?:将|本预案将|全|按照)", "", subject[1]) if subject else ""
                if not unit and kind=="分级表述":
                    unit = next((s for s in definitions if re.search(r"(?:^|[,:])"+re.escape(s)+r"的?(?:应急)?响应",text)
                                 and _alias_for(s,definitions,i)), "")
                matches.append((unit, ranks, kind))
                forms.add({"等级区间待核":"other", "超出常规等级":"other", "具名响应":"named", "明确不分级":"ungraded", "仅列级数":"countOnly",
                           "分级表述":"graded"}[kind])
            if re.search(r"(?:防台风?|防汛|抗旱|短临强降雨|暴雨|内涝|洪涝|山洪|洪水|干旱|台风)(?:事件|应急)?(?:按.{1,18})?分为[^,;。]{0,50}[一二三四五六1-6]个等级", text):
                matches.append(("", [], "专项分支级数"))
            if OTHER_RANK.search(text) and not re.search("预警", text):
                forms.add("other")
                if not any(kind == "超出常规等级" for _, _, kind in matches):
                    matches.append(("", [], "超出常规等级"))
            for program in PROGRAMME.finditer(text):
                left, right = text[:program.start()], text[program.end():]
                subject, kind = _association(left,right)
                if left.endswith("启动") and subject and kind in ("启动动作","决定或批准"):
                    ranks = list(dict.fromkeys(LEVELS[r] for r in re.findall(RANK_TOKEN, program[1])))
                    matches.append((subject, ranks, "专项工作程序"))
                    forms.add("programme")
            for rank in RANKS.finditer(text):
                if declaration and declaration[0] in ("超出常规等级","等级区间待核"):
                    continue
                left, right = text[:rank.start()], text[rank.end():]
                if re.search(r"(?:分为|设置|分成|划分为|分|共计|共|设|包括)$", left):
                    continue
                subject, kind = _association(left, right)
                ranks = list(dict.fromkeys(LEVELS[r] for r in re.findall(RANK_TOKEN, rank[1])))
                if kind not in ("终止线索","联动前提","条件提及","否定或暂缓","授权待核","预警线索","预警与响应对应"):
                    pending = REQUEST.search(left)
                    if pending and not re.search("未|不|拟|建议|要求|提出|不得|是否",left[:pending.start()].rsplit(",",1)[-1]):
                        matches.append((pending[1],ranks,"报批环节"))
                    signed = SIGNED_BY.match(right) or (ISSUED_RANK.search(left) if right.startswith("启动命令") else None)
                    if signed and not PROPOSAL.search(left.rsplit(",",1)[-1]+signed[1]) and not re.search(
                            r"未|不|拟|决定|批准|响应|签发|启动|终止|接到|收到|转发",signed[1]):
                        matches.append((signed[1],ranks,"签发环节"))
                        forms.add("graded")
                        continue
                if pair := AREA_PAIR.search(left):
                    units = re.split(r"[或、和]", pair[1])
                    if (pair[2] and len(ranks)==len(units) and not PROPOSAL.search(left.rsplit(",",1)[-1])
                            and kind not in ("授权待核","终止线索","否定或暂缓","联动前提","条件提及","预警线索")):
                        matches.extend((u,[r],"分列对应") for u,r in zip(units,ranks))
                        forms.add("graded")
                    else:
                        matches.append((pair[1],ranks,"主体待核"))
                    continue
                if signature := SIGN.search(left):
                    prefix = left[:signature.start()].rsplit(",",1)[-1]
                    if (not PROPOSAL.search(prefix) and not re.search("不|未|拟|暂缓", prefix)
                            and kind not in ("授权待核","终止线索","否定或暂缓","联动前提","条件提及","预警线索")):
                        matches.append((signature[2], ranks, "报批环节" if signature[1].startswith("报") else "签发环节"))
                if kind == "组织实施" and re.match(r"^,?由",right):
                    starter, role = _association(left, "")
                    if starter and role in ("启动动作","决定或批准"):
                        matches.append((starter,ranks,role))
                if len(ranks) > 1 and (pairs := PARALLEL.search(left)):
                    units = re.split(r"[、,和及]", pairs[1])
                    if (not PROPOSAL.search(pairs[0]) and len(units)==len(ranks)==len(set(units))
                            and all(u in TIERS or u.endswith("级") and u[:-1] in TIERS for u in units)):
                        matches.extend((u, [r], "分列对应") for u,r in zip(units,ranks))
                        forms.add("graded")
                        continue
                if kind not in ("预警线索", "否定或暂缓", "建议或请示", "联动前提", "终止线索", "职责待核"):
                    forms.add("graded")
                matches.append((subject, ranks, kind))
                # A precondition can name an approval or request, followed by a separate actor starting measures.
                prior = re.search(rf"(报请|报|经|由)({ACTOR})(?:研究)?(同意|批准|审定)后?,(?:由)?[^,;。]{{0,20}}启动(?:本级|[省市州县区]级)?$",left)
                if (prior and kind in ("正文等级","启动动作","明确层级","决定或批准") and not
                        re.search("不得|未|不予|建议|提请|申请|请求|若|拟",prior[0])):
                    role = "报批环节" if prior[1].startswith("报") or right.startswith("措施") else "决定或批准"
                    if prior[1].startswith("报") and (proposer := re.search(rf"({ACTOR})$",left[:prior.start()])):
                        matches.append((proposer[1],ranks,"建议或请示"))
                    matches.append((prior[2],ranks,role))
                if kind == "建议或请示" or (kind == "联动前提" and "响应命令由" in right):
                    trail = re.split(r"终止|结束|解除|另行|启动|[ⅠⅡⅢⅣⅤIV一二三四五1-5]级", right, maxsplit=1)[0][:90]
                    for step in CHAIN.finditer(trail):
                        if (kind == "联动前提" and step[3] != "签发") or NEGATIVE.search(left.rsplit(",",1)[-1]):
                            continue
                        if re.search("应急处置|转移|补偿|拨付|发布预警|调拨|经费|物资", trail[:step.start()]):
                            break
                        intermediate = re.match(r",再?报请?[^,;。]{1,28}(?:决定|批准|同意)",trail[step.end():])
                        role = ("审核环节" if step[3] == "审核" or intermediate else "签发环节" if step[3] == "签发"
                                else "报批环节" if step[1].startswith("报") else "决定或批准")
                        matches.append((step[2], ranks, role))
            for subject, ranks, kind in matches:
                key = (loc, number, subject, tuple(ranks), kind)
                if key in seen or len(seen) >= LIMIT:
                    continue
                seen.add(key)
                side = relation(subject, home)
                extra = {}
                if kind in ("签发环节","分级表述") and (ref := _alias_for(subject,definitions,i)):
                    side, extra["definition"] = "本级",ref
                eligible = bool(subject and side!="待核" and ranks and kind in (
                    "分级表述", "分列对应", "专项工作程序", "名义启动", "启动动作", "决定或批准", "组织实施", "明确层级", "联动前提", "报批环节", "签发环节"))
                if kind == "联动前提" and side != "其他层级":
                    eligible = False
                bucket = clues if eligible else signals
                bucket.append(dict(levels=ranks, subject=subject, relation=side, kind=kind,
                                   location=loc, line=number, endLine=end_line, quote=excerpt.strip() if len(raw)>420 else raw, **extra))
    def collect(side, kinds=None):
        return {r for c in clues if c["relation"] == side and (not kinds or c["kind"] in kinds) for r in c["levels"]}
    local, other = collect("本级"), collect("其他层级")
    decisions = collect("本级", ("决定或批准",))
    unresolved = {r for c in signals if c["kind"] in ("分级表述", "正文等级", "主体待核", "组织实施", "决定或批准", "启动动作", "标题与启动条款", "专项工作程序", "签发环节") for r in c["levels"]}
    structure = "conflict" if "ungraded" in forms and len(forms)>1 else next(
        (k for k in ("ungraded", "other", "graded", "programme", "named", "countOnly") if k in forms), "unknown")
    return dict(localCandidates=sorted(local), otherCandidates=sorted(other), sharedOrConflicting=sorted(local & other),
                decisionCandidates=sorted(decisions), unconfirmedDecision=sorted(local - decisions),
                unassignedCandidates=sorted(unresolved - local - other),
                implementationCandidates=sorted(collect("本级", ("组织实施",))),
                approvalChainCandidates=sorted(collect("本级", ("报批环节", "签发环节"))), structure=structure,
                observedForms=sorted(forms), clues=clues, signals=signals, truncated=len(seen)>=LIMIT,
                reviewRequired=True, note="本级线索含分级、启动及组织实施，决定或批准单列。未命中不代表无权或不分级。")
