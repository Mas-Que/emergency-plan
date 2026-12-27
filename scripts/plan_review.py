"""Additional, read-only review of public or local texts. Does not alter core plan or workflow items."""
import re
from html import escape

from native_workflow import _explicit_fields, _named_units
from plan_profile import clean, profile, text_spans
from response_review import NEGATIVE, PROPOSAL, UNRESOLVED, review_scope
from rules import AGENCY

SKILL_VERSION = "1.6.0"
LABELS = {"report":"信息报送", "meet":"会商研判", "start":"启动程序", "dispatch":"处置与保障",
          "end":"响应终止", "review":"恢复与评估"}
FORMS = {"programme":"发现分级专项工作程序", "graded":"发现数字响应表述", "named":"发现具名响应", "countOnly":"仅见响应级数",
         "ungraded":"发现明确不分级表述", "other":"出现超出常规范围的分级，须逐项核对原文", "conflict":"分级表述有冲突", "unknown":"响应结构待核"}
ACTION = (
    ("review", r"(?:将|组织|开展|完成|进行|负责|及时|编制|制定|形成|提交|做好|启动|实施|全面|事后).{0,20}(?:调查评估|总结评估|处置评估|抚恤|抚慰|善后|灾后恢复|复盘|工作总结|恢复重建|损失评估|总结报告|工作进行评估|总结报送)"),
    ("end", r"由启动[^,;。]{0,16}响应的[^,;。]{1,20}(?:终止|结束|解除)(?:应急)?响应|(?:建议|决定|宣布|同意|批准|提出|可以|予以|发布|适时|报请|及时|按程序|应当|负责|自动|同步).{0,12}(?:终止|结束|解除)(?:[^,、]{0,9}级)?(?:应急)?响应(?!后)|(?:应急)?响应(?:即行|随之|同时|自动|相应|同步|自行|立即)(?:结束|终止|解除)|(?:决定|宣布|批准|提出|建议)(?:应急)?响应(?:结束|终止)|(?:宣布|批准|决定)解除应急状态|(?:宣布|批准|决定)应急(?:终止|结束)"),
    ("start", r"响应(?:的?启动)?由[^,。;]{1,36}(?:批准|决定|同意)启动|(?:决定|批准|同意|宣布|提出|建议|报请|负责|立即|及时|同步|自行|视情|按程序|适时|下令|可以|相应)?启动(?:[一-龥IV1-5、]{0,16}?)响应(?!后|期间|时|以来|的条件|措施|的情形)|(?:提出|报请|作出).{0,12}启动(?:的)?(?:建议|决定|请示)|(?:立即|负责|宣布|决定|批准|建议|提出|提请|下达|及时|迅速|同步|并)?启动(?:本|[一-龥]{0,12}应急(?:救援)?|[一-龥]{1,10}工作)预案(?!后|时|期间)|签发.{0,12}响应命令|响应的?基础上启动|启动[一二三四五IV1-5、级]{1,14}级应急工作程序(?!后|时|期间)"),
    ("meet", r"(?:组织|召集|召开|主持|进行|负责|牵头|开展|参加|及时|联合|专题|综合|集中|立即|紧急).{0,18}?(?:会商|研判|分析研判|预测分析|指挥部会议)|(?:主持|召开|召集)[^,;。]{0,26}会议|(?:会商|研判)(?:确定|分析|提出|研究)|分析研判[^,;。]{1,28}(?:影响|趋势|形势|态势|范围)"),
    ("report", r"(?:负责|做好|组织|开展).{1,32}信息(?:收集汇总|汇总报送|统计上报)|向[^,;。]{1,38}?(?:上报|报送|报告|通报|汇报)|(?:立即|及时|随时|逐级|迅速|第一时间|如实|书面|电话|每[日天]|[天时分]内|收集|汇总|将).{0,24}?(?:上报|报送|报告|续报|通报|汇报)|(?:报送|报告|上报)(?:至|给|上级|省|州|市|县|区|镇|街道|主管部门|指挥部|应急管理部门|国务院)|(?:实行|做好|组织|负责|及时)(?:首报|续报|终报)"),
    ("dispatch", r"(?:发出|下发|发布|印发)(?:防台风?|防汛|抗旱|抢险|转移|撤离|应急处置|防御)工作通知|(?:立即|组织|负责|及时|协调|做好|落实|开展|下达|迅速|派出|部署|采取|督促|通知|指导|协助|带领|带队|派遣|调集|下拨|调拨|调动|停止|恢复|实施|紧急|依照|加强|指令|安排|调度|派员|派人|前往|派驻|保障|抢修|第一时间).{0,36}?(?:转移|疏散|安置|撤离|避险|排涝|抢险|救援|救助|救治|搜救|搜寻|抢修|调度|调运|调拨|调集|抽排|集结|赶赴|疏导|进驻|赴现场|封闭|封控|停运|停课|停工|保供|巡查|值守|值班|警戒|应急供水|恢复供[电水气热]|物资|队伍|力量|交通管制|工作组|前方指挥部|防御工作|责任网格|通知群众|限流|减排|处置工作|流通企业)"),
)
ACTION = tuple((stage, re.compile(pattern)) for stage, pattern in ACTION)
OWNER = re.compile(r"^(?:由|经)?((?:事发地|属地|本|各)?(?:街道|乡镇|镇|村|乡|社区|校|学校|国家|国务院|省|州|市|县|区|指挥部|应急|值班室|现场|运营|供热|供水|工作组|部门)"
                   r"[^，。；,;：:、]{0,16}?(?:办事处|办公室|防指办|防办|防指|指挥部|指挥长|指挥机构|人民政府|政府|工作组|村委会|居委会|村民委员会|居民委员会|值班室|指挥中心|中心|领导小组|管理部门|部门|单位|企业|公司|主任|领导|部|局|厅|委|校长|小组|组长))"
                   r"(?=报请|提请|请示|指导|督促|要求|率|应|立即|及时|负责|会同|组织|通知|迅速|宣布|决定|向|报告|开展|提出|建议|主持|启动|同步|根据|每|安排|派|调|接到|批准|报送|做好|采取|在|按照|对|要|加强|实施)")
CONDITIONAL = re.compile(r"^(?:在[^，,。；]{1,60}(?:前|时|后|期间)|(?:当|发生|接到|出现|符合|达到|接报|收到|依据|按照|根据|经|如|若)[^，,。；]{1,60}|[^，,。；]{1,46}(?:时|后))(?=[，,])")
# Record the exact threshold and its context, not a guessed comparison or a runnable expression.
COMPARE = (r"(?:(?:尚未|不得|不能|不应|不宜|不|未)?(?:大于等于|小于等于|超过|高于|低于|大于|小于|少于|多于|达到|达|满|足)"
           r"|[>＜<＞][=＝]|[≥≤<>＝=＞＜])")
INDICATOR = re.compile(
    rf"(?<![\d.．不未无非勿+-])(?P<op>{COMPARE})?(?P<value>[-−+]?\d+(?:[,，]\d{{3}})*(?:[.．]\d+)?(?:[-—至~～–]\d+(?:[.．]\d+)?)?|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ](?=度))"
    r"(?P<unit>万?平方米|万?平方公里|万?平方千米|万?公顷|万?亩|毫米|厘米|千米(?:/小时|每小时)?|公里(?:/小时|每小时)?|"
    r"米/秒|米每秒|米|万?立方米(?:/秒|每秒)?|微克/立方米|万?千瓦时?|兆瓦|万?人次|万?人|万?户|万?元|亿元|万?吨|艘|座|辆|架|处|"
    r"个(?:县[（(]市[）)]|区县|县区|省份|乡镇|街道|社区|村庄|行政村|基站|市|州|县|区|镇|乡|村)|"
    r"小时|分钟|天|日|年一遇|摄氏度|℃|°C|级|度|[％%]|mm/h|km/h|m(?:³|3|\^3)/s|m/s|mm|cm|km[2²]|m[2²]|km|MW|kWh|kW|m)"
    r"(?P<second>[-—至~～–][-−+]?\d+(?:[.．]\d+)?(?P=unit))?(?![A-Za-z0-9²³/^·／每])(?P<tail>(?:[（(]不?含[）)])?(?:[及或]?以上|[及或]?以下|以内|及?以外)?)"
    rf"|(?:AQI|空气质量指数){COMPARE}\d+(?![\d.．])", re.I)
DURATION_RANGE = re.compile(r"\d+(?:[.．]\d+)?\s*(?:分钟|小时|个工作日|日|天)?\s*[-—–至到~～]\s*"
                            r"\d+(?:[.．]\d+)?\s*(?:分钟|小时|个工作日|日|天)之?内")
CONTACT = re.compile(r"(?:\+?86[- ]?)?1[3-9]\d{9}|0\d{2,3}[- ]?\d{7,8}(?:-\d{1,5})?|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
ACTION_LIMIT = 400
FACT_LIMIT = 180


def _stage(part):
    text = clean(part)
    if not 4 <= len(text) <= 600 or re.match(r"^(?:依据|参照|根据《|附录|通讯录|联系电话)", text):
        return ""
    text = re.sub(r"(?:收到|获悉|接到)[^,;。]{0,32}启动[^,;。]{0,22}响应的?通知(?:后)?", "", text)
    text = re.sub(r"^(?:当|若|如|在)?[^,;。]{0,30}?启动[^,;。]{0,15}响应(?:后|期间|时|以来)", "", text)
    if (text.startswith(("用于","旨在","以便")) or re.search(r"(?:建立健全|完善|健全|建立)[^。;]{1,45}(?:机制|制度|体系)",text)
            or re.search(r"启动[^,;。]{1,18}响应,并对[^;。]{1,24}提出要求的$",text)):
        return ""
    if re.search(r"(?:认为有必要|其他需要|其它需要|确保[^,;。]{0,15})启动",text):
        return ""
    if NEGATIVE.search(text) or re.search("启动[^,;。]{0,20}响应的?(?:其他)?(?:条件|情形|标准|情况|需要的物资|需求)", text):
        return ""
    if re.search("响应(?:结束|终止)后|应急结束后", text):
        text = re.split("响应(?:结束|终止)后|应急结束后", text, maxsplit=1)[1]
    if re.match(r"^(?:[（(]?[一二三四五六七八九十\d.]+[、.)）]?)?(?:响应启动|启动响应|应急响应启动|启动[ⅠⅡⅢⅣⅤIV一二三四五\d]+级(?:应急)?响应)(?:程序|条件|标准|措施|权限|情形|要求|的条件)[:：]?$", text):
        return ""
    text = re.sub(r"启动[^,;。]{0,16}响应的(?:人民)?(?:政府|机构|指挥部|部门)(?![^,;。]{0,10}(?:终止|结束|解除))", "", text)
    for stage, pattern in ACTION:
        if pattern.search(text):
            return stage
    return ""


def _actor(text):
    subject = re.sub(r"^(?:[（(][一二三四五六七八九十0-9]+[）)]|[一二三四五六七八九十0-9]+[、.])\s*", "", text)
    subject = re.sub(r"^启动权限[:：]", "", clean(subject))
    if "由" in subject.split(",",1)[0]:
        subject = subject.split(",",1)[0].rsplit("由",1)[1]
    explicit = re.match(r"^(?:由)?([^,;。:]{2,44}?)(?:共同|直接)?(?:决定|批准|同意)启动", subject)
    if explicit and not re.search("报请|提请|向|建议|条件|根据|请求|是否|上报|接到|通知|督促|视情|要求", explicit[1]):
        return explicit[1]
    actor = OWNER.match(subject) or AGENCY.match(subject)
    if not actor or re.search("向|报告|提出|建议|启动|通知|会同|开展|组织|收到|接到|获悉|响应由|负责|要求|申请|决定|指示|督促|按照|报请|请示|提请|指导|率|应当|受委托|批准|审核|同意|协调|配合|协助|派出|带领|会商|结束|终止", actor[1]):
        return ""
    return actor[1]


def _actions(raw):
    # Keep the surrounding clause for dependent, coordinated and conditional actions.
    for sentence in re.split(r"[。；;！？]", raw):
        sentence = sentence.strip()
        if not sentence or len(sentence)>1200 or CONTACT.search(sentence):
            continue
        if re.search(r"启动[^,;。]{1,18}响应,并对[^;。]{1,24}提出要求的$",clean(sentence)):
            continue
        chunks = []
        for piece in re.finditer(r"[^，,]+", sentence):
            if (stage := _stage(piece[0])):
                gate = re.search(r"(?:确认|核实|认定)[^，,。；]{1,28}后[，,]$",sentence[:piece.start()]) if stage=="start" else None
                text = sentence[gate.start():piece.end()] if gate else piece[0]
                chunks.append((stage, text.strip()))
        if not chunks or (len(chunks)==1 and not NEGATIVE.search(clean(sentence))):
            if (stage := _stage(sentence)):
                chunks = [(stage, sentence)]
        for stage, text in chunks:
            condition = CONDITIONAL.match(sentence)
            gate = condition[0] if condition else ""
            if gate and text == gate and gate.startswith(("当","在","若","如")) and gate.endswith(("后","时","期间")):
                continue
            if gate and re.match(r"(?:根据|依据|按照).{0,60}(?:原则|规定|条款|要求|办法|预案)$",gate):
                gate=""
            if (gate and text!=sentence and re.search("接到|接报|收到",gate) and
                    not sentence[len(gate)+1:].lstrip().startswith(text) and
                    re.match(r"^(?:由)?[省市州县区乡镇村街][^，,。；]{1,22}(?:局|厅|中心|部门|指挥部|政府|委)",clean(text))):
                gate=""
            if stage=="start":
                if near := re.search(r"(?:符合|满足|达到)[^，,。；]{1,24}启动(?:条件|标准)(?:的|时|后)?(?=[，,]\s*(?:立即|迅速|应当|应|及时)?启动)",sentence):
                    gate=near[0]
                elif complex_gate := re.match(r"当[^，,。；]{1,60}(?:[，,]或[^，,。；]{1,60})+(?:[，,](?:产生|造成|且|并)[^，,。；]{1,24})?(?=[，,]\s*启动)",sentence):
                    gate=complex_gate[0]
                elif state := re.search(r"对([^，,。；]{1,24}出现的[^，,。；]{1,15}应急状态)(?:做出|作出)启动",text):
                    gate=state[1]
            prerequisite = re.search(r"在[^,，。；]{1,55}?(?:尚未|未)启动[^,，。；]{1,24}?响应(?:之)?前(?=[，,])",sentence)
            if prerequisite:
                gate = sentence[:prerequisite.end()] if condition and condition.end()+1==prerequisite.start() else prerequisite[0]
            if stage=="start" and (direct := re.match(r"(?:确认|核实|认定)[^，,。；]{1,28}后(?=[，,])", text)):
                gate = direct[0]
            actor = _actor(text)
            if gate and text == sentence and (not actor or gate.startswith("经")):
                actor = _actor(sentence[len(gate)+1:])
            timing, output = _explicit_fields(text, gate)
            spaced = re.search(r"\d+(?:\s+\d+)+\s*(?:分钟|小时|个工作日|日|天)之?内", text)
            if (window := DURATION_RANGE.search(text)) and timing.get("literal") and timing["literal"] in window[0]:
                timing = dict(literal=window[0],reviewRequired=True)
                if gate:
                    timing["anchor"] = gate
            elif spaced and timing.get("literal") and spaced[0].endswith(timing["literal"]):
                timing = dict(literal=spaced[0], reviewRequired=True)
            if timing and (anchor := re.search(r"(接报|接到[^，。,；]{1,15}|收到[^，。,；]{1,15}|事发|事故发生|事件发生)(后|之时起|起)(?=\s*\d)", text)):
                timing["anchor"] = anchor[0]
            role = ""
            if stage in ("start", "end"):
                action_part = clean(text[len(gate)+1:] if gate and text == sentence and text.startswith(gate) else text)
                decision_clause = next((piece for piece in action_part.split(",") if _stage(piece)==stage),action_part)
                actor = _actor(decision_clause)
                if UNRESOLVED.search(clean(sentence)):
                    role,actor = "授权待核",""
                elif re.search(r"(?:视情|酌情|必要时)(?:可)?启动", decision_clause):
                    role = "视情启动"
                elif stage=="end" and re.search(r"(?:视情|酌情|必要时)(?:可)?(?:宣布|决定)?(?:应急)?(?:响应)?(?:终止|结束|解除)",decision_clause) and not re.search("建议|提请|报请|请示",decision_clause):
                    role="视情终止"
                elif PROPOSAL.search(decision_clause):
                    role = "建议或请示"
                elif re.search("批准|决定|同意",decision_clause):
                    role = "决定或批准"
                else:
                    role = "动作线索"
            if stage == "start" and re.search("后|时|期间", text[-2:]):
                continue
            recipients = _named_units(text, r"向([^，。；：]{2,38}?)(?:及时|立即|书面|电话|如实|逐级)?(?:报告|报送|上报|通报|汇报)")
            yield dict(stage=stage, role=role, text=text, owner=actor, context=sentence, timing=timing,
                       recipients=recipients, output=output, trigger=gate, reviewRequired=True, dispatchAllowed=False)


def _facts(raw):
    for clause in re.split(r"[。；;！？]", raw):
        if len(clause)>900 or CONTACT.search(clause):
            continue
        # Remove typesetting spaces only for matching. Always display the original span, including wraps.
        offsets = [i for i,ch in enumerate(clause) if not ch.isspace()]
        compact = "".join(clause[i] for i in offsets)
        hits = list(INDICATOR.finditer(compact))
        skip_to = 0
        for i,hit in enumerate(hits):
            if hit.start()<skip_to:
                continue
            if re.search(r"(?:否认|不应|不能|不宜|不得|不足|不超过|未达|并非|不|未)$", compact[:hit.start()]):
                continue
            lead, rest = compact[max(0,hit.start()-18):hit.start()], compact[hit.end():]
            # A magnitude or intensity belongs to the earthquake wording, never to a response number.
            if hit["unit"] == "级" and not (re.match(r"(?:破坏性|有感|强有感)?地震", rest) or
                    ("震级" in lead and not re.match(r"(?:应急)?响应|预警|灾害响应", rest))):
                continue
            if hit["unit"] == "度" and "烈度" not in lead:
                continue
            duration = hit["unit"] in ("小时","天","分钟") and (
                re.search(r"(?:中断|失联|持续|连续|停运|停水|停电|停气|停热|受阻)$",lead) or re.match("尚未|仍未",rest))
            if hit["unit"] and not (duration or hit["second"] or hit["op"] or hit["tail"] or hit["unit"] in ("级","度")
                                    or re.search(r"\d[-—至~～–]\d", hit["value"])):
                continue
            if not duration and hit["unit"] in ("小时","分钟","天","日") and (re.search("报送|报告|上报|接报|值守|值班|续报|通知|发布", clause) or
                    hit["tail"] and "以内" in hit["tail"]):
                continue
            stop,unit = hit.end(),hit["unit"] or ""
            # Merge only adjacent opposite bounds of one metric, never two independent conditions.
            if unit and i+1<len(hits):
                nex = hits[i+1]
                sep = compact[stop:nex.start()]
                lower = "以上" in hit["tail"] or hit["op"] in ("超过","大于","大于等于","高于",">",">=","＞","≥")
                upper = "以下" in (nex["tail"] or "") or nex["op"] in ("低于","小于","小于等于","少于","<","<=","＜","≤")
                compatible = unit == nex["unit"] or {unit,nex["unit"]} <= {"元","万元","亿元"}
                if lower and upper and compatible and sep in ("","、","，",",","且","并且"):
                    skip_to = stop = nex.end()
                    if unit!=nex["unit"]:
                        unit += "、"+nex["unit"]
            literal = clause[offsets[hit.start()]:offsets[stop-1]+1]
            yield dict(literal=literal, quote=clause.strip(), unit=unit,
                       connectors=list(dict.fromkeys(re.findall("并且|或者|同时|且|或(?!以[上下])", clause))),
                       reviewRequired=True)


def annotate(pages, result):
    """Append clues beside the stable automatic result. Never rewrite a reviewed package."""
    result["skillVersion"] = SKILL_VERSION
    result["planProfile"] = profile(pages, result)
    result["responseReview"] = review_scope(pages, result)
    actions, facts = [], []
    for loc, line, end_line, raw in text_spans(pages):
        if len(actions) < ACTION_LIMIT:
            for action in _actions(raw):
                actions.append(dict(id=f"review-{len(actions)+1}", location=loc, line=line, endLine=end_line, **action))
                if len(actions)>=ACTION_LIMIT:
                    break
        if len(facts)<FACT_LIMIT and re.search(r"\d|烈度", raw):
            for f in _facts(raw):
                facts.append(dict(location=loc, line=line, endLine=end_line, **f))
                if len(facts)>=FACT_LIMIT:
                    break
    result["indicatorReview"] = facts
    result["actionReview"] = dict(actions=actions, reviewRequired=True, truncated=len(actions)>=ACTION_LIMIT,
                                  indicatorsTruncated=len(facts)>=FACT_LIMIT)


def _cell(text, limit=130):
    value = CONTACT.sub("〔联系方式已隐藏〕", str(text)).replace("\n"," ").replace("\r"," ").strip()
    value = re.sub(r"([\\|\[\]*_\x60])", r"\\\1", value)
    return escape(value[:limit], quote=False) + ("…" if len(value)>limit else "")


def markdown_review(data):
    """Produce a working checklist, without publishing raw documents or changing approval status."""
    p, r, a = data["planProfile"], data["responseReview"], data["actionReview"]
    ranks = lambda seq: "、".join(seq) or "待核"
    lines = ["# "+_cell(p["title"] or "预案题名待核", 90),
             "", f"只读初筛 · Skill {SKILL_VERSION} · 原件解析 {data['ruleVersion']} · 未启用", "",
             "## 适用范围与响应层级", "",
             f"- 预案层级候选为 **{_cell(p['tier'] or '待核')}**，依据为{p['tierBasis'] or '待核'}。涉及专题为{ranks(p['topics'])}。",
             f"- {p['tierCheck']}。",
             ("- 基础解析列出 "+ranks(data["levels"])+"。" if data["levels"] else "- 基础解析未列出等级。")+
             "补充核对得到的线索为“"+FORMS[r["structure"]]+"”。",
             f"- 本级相关线索为 {ranks(r['localCandidates'])}。其中决定或批准线索为 {ranks(r['decisionCandidates'])}，组织实施线索为 {ranks(r['implementationCandidates'])}。",
             f"- 报批、签发环节线索为 {ranks(r['approvalChainCandidates'])}，仍需核对生效条件和实际决定人。",
             f"- 其他层级线索为 {ranks(r['otherCandidates'])}。交叉项为 {ranks(r['sharedOrConflicting'])}。",
             "- 仅据已定位文字列出候选。空白不代表无职责，提议、批准、实施和终止须分别核定。"]
    if city := p.get("cityReference"):
        lines.append(f"- 行政区划参考为{city['year']}年民政部代码表，{_cell(city['name'])}的代码为 {city['code']}，对应{city['tier']}。")
    if len(r["observedForms"])>1:
        lines.append("- 同时出现多种表述，逐条核对适用分支。"+"、".join(FORMS[k] for k in r["observedForms"])+"。")
    if r["localCandidates"] and r["unassignedCandidates"]:
        lines.append("- **本级候选可能不完整**，请检查其他等级的启动、签发和实施条款是否属于本级。")
    if "programme" in r["observedForms"]:
        lines.append("- 专项工作程序单独登记，须核实与正式响应的关系，不据此认定批准权。")
    if any(c["kind"] in ("专项分支级数", "启动与事件对应") for c in r["signals"]):
        lines.append("- 请单独核对各灾种的分级与联动。外部启动和本级事件之间的对应关系不能代替本级启动依据。")
    if r["sharedOrConflicting"]:
        lines.append("- 同一等级在多级主体中出现，请分列各自启动、承接或配合的原文。")
    if p["evidence"]:
        lines.append("- 题名与层级出处为"+"、".join(_cell(e["location"])+f" 行{e['line']}" for e in p["evidence"])+"。")
    if r["unconfirmedDecision"]:
        lines.append("- **本级决定依据待补**，涉及 "+ranks(r["unconfirmedDecision"])+"。请查启动程序和审批表。")
    if r["unassignedCandidates"]:
        lines.append("- 尚未确定归属的数字响应线索为 "+ranks(r["unassignedCandidates"])+"。")
    lines.extend("- "+_cell(w) for w in p["warnings"])
    if data.get("webSource"):
        lines.append("- 网页仅供初筛，须取得正式原件核对时效、附件及依据。")
    if data.get("pdfScan"):
        lines.append("- 存在扫描识别或未读页，须对照原页，不能直接作核验引文。")
    if a["truncated"] or a["indicatorsTruncated"] or r["truncated"]:
        lines.append("- 部分线索达到预览上限，请回看原件剩余条款。")
    for topic, cue in p["checkPoints"].items():
        lines.append(f"- {topic}需核对{cue}。")
    def table(title, heads, rows):
        lines.extend(["", "## "+title, ""])
        if not rows:
            lines.append("尚无可靠线索，待核原件。")
            return
        lines.extend(["| "+" | ".join(heads)+" |", "|"+"---|"*len(heads)])
        lines.extend("| "+" | ".join(_cell(v) for v in row)+" |" for row in rows)
    def place(x):
        label = x["location"]+f" · 行{x['line']}"
        if x.get("endLine",x["line"]) > x["line"]:
            label += f"–{x['endLine']}"
        return label
    def subjects(level, side, kinds=()):
        return "、".join(dict.fromkeys(c["subject"]+"（"+c["kind"]+"）" for c in r["clues"]
                      if level in c["levels"] and c["relation"]==side and (not kinds or c["kind"] in kinds))) or "待核"
    levels = sorted(set(r["localCandidates"]+r["otherCandidates"]+r["unassignedCandidates"]))
    if levels:
        table("分级核对", ["等级","本级决定或批准","本级报批或签发","本级启动或实施","其他层级"],
              [(level, subjects(level,"本级",("决定或批准",)), subjects(level,"本级",("报批环节","签发环节")),
                subjects(level,"本级",("启动动作","组织实施","专项工作程序","标题与启动条款","名义启动")), subjects(level,"其他层级")) for level in levels])
    table("等级、预警与权限线索", ["关系","性质","等级","原文主体","出处","原文"],
          [(c["relation"], c["kind"], "、".join(c["levels"]) or "—", c["subject"] or "待核", place(c), c["quote"])
           for c in r["clues"]+r["signals"]])
    links = [(c["subject"], "机构简称" if key=="definition" else "前一小标题",place(c),place(c[key]),c[key]["quote"])
             for c in r["clues"]+r["signals"] for key in ("heading","definition") if key in c]
    if links:
        table("跨段依据核对", ["主体","关联方式","动作出处","关联出处","关联原文"],links)
    table("量值与条件核对", ["原词","连接词","出处","原文条件"],
          [(f["literal"], "、".join(f["connectors"]) or "—", place(f), f["quote"]) for f in data["indicatorReview"]])
    def action_row(c):
        stage = LABELS[c["stage"]] + (" · "+c["role"] if c["role"] else "")
        who = (c["owner"] or "主体待核")+(" → "+"、".join(c["recipients"]) if c["recipients"] else "")
        when = " · ".join(dict.fromkeys(t for t in (
            c["trigger"], c["timing"].get("anchor"), c["timing"].get("literal")) if t)) or "—"
        return stage, who, when, c["text"], place(c)
    table("分动作核对", ["环节与性质","主体及报送对象","前提与时限","动作原文","出处"],
          [action_row(c) for c in a["actions"]])
    lines.extend(["", "长句截取前 130 字，完整分句及上下文见同次导出的 JSON 与原件。表内动作不自动进入主流程。请核明适用等级、专项分支、时限起点和原文证据后再编入禁用审阅包。", ""])
    return "\n".join(lines)
