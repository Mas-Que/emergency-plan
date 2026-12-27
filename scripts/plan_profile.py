"""Source-bound plan identity and review prompts. No incident facts or severity assumptions."""
import json
import re
from functools import lru_cache
from pathlib import Path
from unicodedata import normalize

# These are questions for the reader, never implied requirements or thresholds.
TOPICS = (
    ("总体", r"总体(?:应急)?预案|综合应急预案|村(?:\(社区\))?突发事件应急预案", "专项衔接、启动层级、属地与行业分工"),
    ("地震", "地震|抗震救灾", "震级、烈度、区域、伤亡口径及专项事件"),
    ("地质灾害", "地质灾害|滑坡|崩塌|泥石流|地面塌陷", "险情与灾情、威胁人数、转移范围"),
    ("自然灾害救助", "自然灾害救助|受灾群众|基本生活保障", "救助范围、安置及生活困难人口、倒损住房"),
    ("森林草原火灾", "森林(?:草原)?(?:火灾|防火|防灭火)|草原火灾|林火", "火场位置、受害面积、持续时间、增援权限"),
    ("火灾", r"^(?!.*(?:森林|草原|林火)).*(?:火灾|灭火救援|消防)", "场所、受困人员、火势及救援任务"),
    ("山洪", "山洪", "雨量时段、成灾水位、转移对象和指令来源"),
    ("内涝", "内涝|排水防涝|城市防涝", "积水深度、持续时间、受影响路段"),
    ("水库与堤防", "水库|水利工程|堤防|大坝|溃坝", "工程险情、水位、下游影响区域、调度权限"),
    ("防汛", "防汛|防洪|洪涝|洪水|抗洪", "水系、站点、水位与流量、工程险情"),
    ("干旱", "抗旱|干旱|旱灾|旱情", "受旱面积、饮水困难人数、供水保障期"),
    ("台风", "台风|防台|抗台", "预警与行动关系、影响时间、转移与复工"),
    ("风暴潮", "风暴潮", "潮位站、增水、影响岸段、时段"),
    ("赤潮", "赤潮", "受影响海域、工作程序、沿岸职责和通报对象"),
    ("蓝藻水华", "蓝藻水华|蓝藻暴发", "涉及水域、供水保障、指挥与属地协同"),
    ("海洋灾害", "海洋灾害|海浪|海冰|海啸|海洋预警", "海区、岸段、波高及预报时效"),
    ("沙尘暴", "沙尘", "能见度、影响范围和持续时间"),
    ("低温雨雪冰冻", "低温|冰冻|冰雪|雪灾|暴雪|雪崩|寒潮|冻雨", "积雪结冰、气温、交通及生命线影响"),
    ("高温", "高温|热浪", "温度、连续天数、预警与响应的区别"),
    ("气象灾害", "气象灾害|暴雨|雷电|大风|龙卷风|冰雹|强对流|大雾", "天气类型、影响地域、预警信号和响应主体"),
    ("重污染天气", "重污染天气|空气重污染|污染天气", "预报时段、AQI、预警解除与响应终止"),
    ("饮用水源", "饮用水(?:水)?源|水源地", "取水口、污染物、影响范围、备用水源"),
    ("突发环境事件", "环境事件|环境污染|水污染|污染事故|溢油", "影响介质、敏感点、跨界报告和监测"),
    ("农业灾害", "农业(?:自然)?灾害|农业(?:重特大|防汛)|农业气象", "作物、受灾面积、农时与统计范围"),
    ("供水", "供水|停水", "供水范围、影响人口、持续时间"),
    ("供热", "供热|供暖|停热", "停供面积、用户数、时长、恢复条件"),
    ("油气管道", "油气管道|长输管道|油气长输|油[（(]气[）)]管道|石油天然气管道", "管线区段、影响区域、属地与企业职责"),
    ("燃气", "燃气|供气|天然气供应", "供气中断范围、持续时间、影响用户"),
    ("电力", "停电|电网|电力|供电", "减供负荷、停电用户占比和恢复标准"),
    ("通信保障", "通信|通讯保障", "中断范围、业务优先顺序、恢复情况"),
    ("轨道交通", "轨道交通|地铁", "停运区段、行车影响、客流和接驳"),
    ("铁路", "铁路|高铁", "线路、行车中断、铁路与属地分工"),
    ("公路交通", "公路|道路交通|交通运输|高速公路|桥梁|隧道", "线路等级、阻断时长、分流和恢复"),
    ("航空", "机场|航空器|民航", "机场区域、航班与旅客、部门衔接"),
    ("渔业船舶", "渔业船舶|渔船", "船籍、作业海域、人员与救助主体"),
    ("水上救援", "水上|水路|搜救|海上|船舶|内河交通", "水域、遇险对象、搜救协调和终止主体"),
    ("矿山事故", "矿山|煤矿|尾矿库", "矿种、涉险人数、企业先期与属地响应"),
    ("生产安全", "生产安全|安全生产|工贸事故", "事故类型、涉险人数、损失和企业先期行动"),
    ("特种设备", "特种设备|电梯事故", "设备类型、故障范围、受困人员"),
    ("旅游", "旅游|景区|游客", "场所、滞留或受困人数、属地协同"),
    ("大型活动", "大型(?:群众性|文化|体育)?活动|大客流|拥挤踩踏", "场所容量、客流变化、承办方和属地分工"),
    ("考试", "人事考试|教育考试|高考|中考|招生考试", "考试组织主体、考点报告、研判及延期决定"),
    ("测绘保障", "测绘|地理信息应急保障", "保障请求、支援和本级响应、成果交接与终止"),
    ("校园", "学校|小学|中学|高校|幼儿园|校园|教育系统", "校方先期行动、教育主管部门、人员清点"),
    ("水务", "水务行业", "水务设施、主管部门、抢修与恢复"),
    ("重要物资保障", "重要物资|应急物资|物资保障", "品类、库存、调拨审批及交接"),
    ("粮食", "粮食|粮油", "市场范围、供应量、储备动用审批"),
    ("生活必需品", "生活必需品|市场供应", "品种、供应范围、持续时间与调拨权限"),
    ("食品安全", "食品安全", "影响范围、报告主体、处置与终止依据"),
    ("药品与器械", "药品|医疗器械", "涉及产品、事件与响应分级、报告责任"),
    ("医疗卫生救援", "医疗卫生救援|紧急医学救援", "救援范围、收治能力与转运衔接"),
    ("金融", "金融突发|金融风险|金融事件", "事件范围、分级处置和报送权限"),
)
TIER_CHECKS = {
    "国家级":"核对中央部门分工、国家响应、地方启动和增援关系",
    "省级":"核对省级指挥主体、部门职责、跨市协调及上报关系",
    "州级":"核对州级批准、县级先期行动和请求省级支援的条件",
    "市级":"核对市级启动权限、行业主管部门与属地县区的分工",
    "县级":"核对县区属地责任、乡镇先期处置和向上报告的对象",
    "乡镇级":"核对乡镇或街道自行启动、接令执行及村社转移的区别",
    "村社级":"核对村、社区的预警传递、人员清点、报告对象和接令方式",
    "单位级":"核对单位内部决策、现场先期动作、主管部门和属地政府衔接",
}
MUNICIPALITY = re.compile(r"^(?:北京|天津|上海|重庆)市")
TOWN = r"乡镇|街道|(?<![城农])乡(?!村)|(?<!城)镇(?!市|区化|化)|.{1,8}城镇$"
INSTITUTION = r"学校|小学|中学|幼儿园|大学|医院|公司|景区|产业园|工业园|园区"
CENTRAL = r"国家(?:[一-龥]{1,12}局|[一-龥]{1,12}部)|国务院|中国气象局|交通运输部|自然资源部|应急管理部|水利部|铁道部|生态环境部"
EXPLICIT = re.compile(r"^(?:预案等级|预案层级)[:：](国家级|省级|州级|市级|县级|区级|乡镇级|街道级|村社级|单位级)$")


def clean(value):
    return re.sub(r"\s+", "", normalize("NFKC", value))


@lru_cache(maxsize=1)
def _city_index():
    try:
        return json.loads((Path(__file__).resolve().parents[1]/"assets/city_codes.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _city(title):
    # Exact initial unit only. A suffix could mistake 峨眉山市 for 眉山市.
    m = re.match(r"^(?:\d{4}年度?)?(?:[^市县区]{1,10}?(?:省|自治区))?([^市()]{1,14}市+)",title)
    if not m:
        return {}, title
    index = _city_index()
    codes = index.get("codes",{})
    name = m[1]
    while name.endswith("市市") and name not in codes:
        name = name[:-1]
    code = codes.get(name)
    if not code:
        return {}, title
    tier = "省级" if code.endswith("0000") else "市级" if code.endswith("00") else "县级"
    # Place names themselves may contain 镇/乡. Still check for a subordinate district, town or unit.
    return dict(name=name, code=code, tier=tier, year=index["year"], source=index["source"]), "某市"+title[m.start(1)+len(name):]


def _tier(title):
    # Stop before jurisdiction-like words in the topic (城市, 农村, 水域, 供热区域 ...).
    title = re.sub(r"^\([^()]{1,18}类\)|^\d{4}年(?:度)?", "", title)
    area = re.split(r"突发|应急|总体|综合|城市(?:供|排|内|轨|燃)|防汛|安全生产|生产安全|自然灾害|地质灾害|重污染|森林|气象|防洪|农业|防台|低温|海洋灾害|生活必需品|市场供应|城市燃气|城镇燃气|地震|山洪|(?:山体)?滑坡|崩塌|泥石流|消防|火灾|防火|防灾|安全事故|洪涝|防涝|防震|水旱灾害|抗旱|重大事故", title)[0]
    area = re.sub(r"[(（]?\d{4}年(?:度)?[）)]?$","",area)
    if re.search(INSTITUTION, area) and not re.search(r"人民政府|管理委员会|管委会", area):
        return "单位级"
    if re.search(r"村\(社区\)|社区\(村\)|村民委员会|村委会|居民委员会|居委会|(?<![农乡])村$|社区$", area):
        return "村社级"
    if re.search(TOWN, area) and not re.search(r"乡村振兴|城镇燃气|[乡镇][^县区旗]{1,6}[县区旗]$", area):
        return "乡镇级"
    if re.match(rf"^(?:国家|{CENTRAL})", area):
        return "国家级"
    if re.search("开发区|示范区|高新区|新区|功能区", area):
        return ""
    area = re.sub(r"^.{1,10}?(?:省|自治区)", "", area)
    if re.search(r"县级市|县|自治旗|旗$|(?<!地)区(?!域)", area):
        return "县级"
    if MUNICIPALITY.match(area):
        return "省级"
    if re.search(r"自治州|州(?!市)|盟|地区", area) and "市" not in area:
        return "州级" if "州" in area else "市级"
    if "市" in area and not area.startswith(("城市", "市场")):
        return "市级"
    return "省级" if re.match(r"^.{1,10}?(?:省|自治区)", title) else ""


def _title_evidence(pages, result):
    web = (result.get("webSource") or {}).get("title")
    meta = clean(result["metadata"].get("planName", ""))
    if web:
        if re.search(r"《[^》]+预案[^》]*》.{0,10}《[^》]+预案|等[一二三四五六七八九十\d]+个?(?:专项)?(?:应急)?预案|预案汇编", web):
            return "", [], "疑似合卷，须拆分原件后分别核对"
        heading = re.sub(r"【[^】]{1,20}】|<br/?>", "", clean(web))
        choice = re.search(r"《([^《》]{2,75}预案(?:\([^()]{1,24}\))?)》", heading)
        label = choice[1] if choice else re.split("修订印发|印发|关于发布", heading)[-1]
        label = re.split(r"[_|—]|-+(?!\d)|的通知", label)[0].strip("《》")
        if not re.search("预案", label) or len(label) > 90:
            label = meta
        return label, [dict(location="网页标题", line=1, quote=web)], ""
    # A split PDF cover can leave only “事故应急预案” in the compatibility metadata.
    cover = [(loc, i, raw) for loc, rows, _, _ in pages[:3] for i, raw in enumerate(rows, 1) if raw.strip()][:32]
    for i, (loc, line, raw) in enumerate(cover):
        s = clean(raw)
        if re.match("^(?:[1一][.、]?)?(?:总则|编制目的|编制依据|制定依据)|^根据《", s):
            break
        if i and cover[i-1][0]==loc and re.fullmatch(r"[^。,:《》]{2,46}预案(?:\([^()]{1,16}\))?",s):
            line_above = clean(cover[i-1][2])
            if re.fullmatch(rf"[^。,:《》]{{1,56}}(?:{INSTITUTION}|股份公司|公司|分公司)",line_above) and not re.search("印发|依据|文件|通知|目录",line_above):
                return line_above+s, [dict(location=l,line=n,quote=body) for l,n,body in cover[i-1:i+1]], ""
        if "预案" not in s or re.search("依据|参照|按照|遵循|贯彻|根据《|关于印发$|^附件.*预案目录", s):
            continue
        if meta and meta not in s:
            for j in reversed(range(max(0, i-3), i)):
                if cover[j][0] == loc and meta in clean("".join(b[2] for b in cover[j:i+1])):
                    return meta, [dict(location=l, line=n, quote=body) for l,n,body in cover[j:i+1]], ""
        if meta and meta in s and len(meta) >= 5:
            label = meta
        elif not meta and re.fullmatch(r"[^。，、：:《》]{2,60}预案(?:\(.{1,18}\))?", s):
            label = s
        else:
            continue
        evidence = [dict(location=loc, line=line, quote=raw)]
        if i and cover[i-1][0] == loc and not _tier(label) and s.startswith(label):
            tail = clean(cover[i-1][2])
            if (re.fullmatch(r"[\u4e00-\u9fff]{2,32}", tail) and _tier(tail)
                    and not re.search("印发|文件|预案|附件|政府办公|通知|目录|[局厅部]$", tail)):
                label = tail + label
                evidence.insert(0, dict(location=loc, line=cover[i-1][1], quote=cover[i-1][2]))
        return label, evidence, ""
    return "", [], "题名未能与封面核对，需回看文件或扫描页"


def _village_command(pages):
    """A village may be the affected area of a plan led by the township."""
    evidence = {}
    for loc, start, end, raw in text_spans(pages):
        text = clean(raw)
        if re.search(r"(?:成立|设立|组建)[^,;。]{0,16}(?:镇|乡|街道)[^,;。]{0,18}指挥部,由(?:镇长|乡长|街道办事处主任)担任(?:总)?指挥",text):
            tag = "command"
        elif re.search(r"(?:^|[,:])(?:由)?(?:镇|乡|街道)[^,;。]{0,16}指挥部(?:应当|应)?(?:根据实际情况,|视情,?)?(?:及时|立即|决定|负责){0,2}启动(?:本|应急|本应急)预案(?!后|时|期间)",text):
            tag = "activation"
        elif re.search(r"(?:本预案由(?:村委会|村民委员会|居委会|社区)启动|(?:村委会|村民委员会|居委会|社区)(?:决定|负责)?启动本预案)",text):
            tag = "self"
        else:
            continue
        evidence.setdefault(tag,dict(location=loc,line=start,endLine=end,quote=raw))
    return evidence


def profile(pages, result):
    title, refs, warning = _title_evidence(pages, result)
    warnings = [warning] if warning else []
    city, jurisdiction = _city(title)
    scope = _tier(jurisdiction) if title else ""
    basis = "题名" if scope else ""
    if scope == "市级" and city:
        scope, basis = city["tier"], "题名与行政区划代码"
        warnings.append(f"市名按{city['year']}年代码表初筛，须核实该版预案适用时的辖区与隶属关系")
    else:
        city = {}
    for loc, rows, _, _ in pages[:3]:
        if "（表格）" in loc:
            continue
        for line, raw in enumerate(rows[:24], 1):
            value = clean(raw)
            declared = EXPLICIT.match(value)
            if declared:
                tier = {"区级":"县级", "街道级":"乡镇级"}.get(declared[1], declared[1])
                if scope and scope != tier:
                    warnings.append("题名与明示层级不一致，需要对照适用范围")
                scope, basis = tier, "明示层级"
            elif not scope and re.fullmatch(CENTRAL, value) and title and "网页标题" not in [r["location"] for r in refs]:
                scope, basis = "国家级", "封面部门"
            else:
                continue
            refs.append(dict(location=loc, line=line, quote=raw))
    if scope == "村社级" and basis == "题名":
        roles = _village_command(pages)
        if "command" in roles and "activation" in roles:
            refs.extend(roles.values())
            if "self" in roles:
                scope, basis = "", ""
                warnings.append("镇村均出现直接启动依据，请先核实适用分支和预案主体")
            else:
                scope, basis = "乡镇级", "指挥机构和启动条款"
                warnings.append("题名所列村社可能仅是保护范围，请核实镇级指挥与村社先期处置的分工")
    if scope == "村社级" and "社区" in title and any(
            re.search(r"各(?:社区)?居委会|下辖.{0,12}社区", line)
            for _, rows, _, _ in pages for line in rows):
        scope, basis = "", ""
        warnings.append("辖有多个居委会，须核查社区管理机构的实际层级")
    if not scope and title and len(refs)==1 and refs[0]["location"]=="网页标题":
        publisher = re.match(r"^([^，。〔【]{2,25}?(?:人民政府(?:办公[厅室])?|人民政府办公室|气象局|应急管理局))关于", clean(refs[0]["quote"]))
        if publisher and _tier(publisher[1]):
            scope, basis = _tier(publisher[1]), "印发主体线索"
            warnings.append("题名未写明行政层级，须排除转发、代发和属地差异")
    if not scope and title and refs and refs[0]["location"] != "网页标题":
        for loc, rows, _, _ in pages[:8]:
            match = next(((i, raw) for i, raw in enumerate(rows, 1)
                          if re.match(rf"^(?:{CENTRAL})(?:成立|设立|负责).{{2,18}}(?:领导小组|指挥部)", clean(raw))), None)
            if match:
                refs.append(dict(location=loc, line=match[0], quote=match[1]))
                scope, basis = "国家级", "正文中央部门牵头线索"
                warnings.append("核对本预案主体及全国适用范围，排除上位预案引用")
                break
    # A generic headline can omit the jurisdiction. Only an explicit applicability clause can fill the gap.
    tags = {name: cue for name, pattern, cue in TOPICS if re.search(pattern,title)}
    if "合卷" not in warning and (not tags or not scope and len(refs)<=1):
        for loc, line, end, raw in text_spans(pages[:80]):
            scope_text = re.search(r"本预案适用(?:于)?[^。;《》]{2,120}", clean(raw))
            if not scope_text:
                continue
            statement = scope_text[0]
            area = re.match(r"本预案适用(?:于)?(?:发生在|在)?([一-龥]{1,14}(?:县|市|区|旗|省|州|镇|乡|街道))(?:行政区域|境内|辖区)",statement)
            found = False
            if not scope and len(refs)<=1 and re.match(rf"本预案适用于(?:{CENTRAL})组织开展的(?:我国|全国)",statement):
                scope,basis = "国家级","中央部门与适用范围"
                found = True
            if not scope and len(refs)<=1:
                department = re.match(r"本预案适用于([^市,]{1,14}市)(?:交通运输局|应急管理局|气象局|教育局|水利局|农业农村局|人民政府)",statement)
                reference = _city(department[1])[0] if department else {}
                if reference:
                    city, scope, basis = reference, reference["tier"], "适用机关与行政区划代码"
                    warnings.append(f"适用机关按{city['year']}年代码表初筛，须核对适用时的区划和部门职责")
                    found = True
            if not scope and len(refs)==1 and area and _tier(area[1]):
                scope,basis = _tier(area[1]),"适用范围"
                found = True
            if not tags:
                tags = {name:cue for name,pattern,cue in TOPICS if re.search(pattern,statement)}
                if tags:
                    found = True
                    warnings.append("题名未细分专题，请核实适用范围中的主灾种及排除事项")
            if found:
                refs.append(dict(location=loc,line=line,endLine=end,quote=raw))
            break
    if not scope and title and len(refs)==1:
        office = re.match(r"^([一-龥]{2,18}办事处)",title)
        for loc, line, end, raw in text_spans(pages):
            literal = clean(raw)
            if (office and not re.search("驻|公司|代表处",office[1]) and
                    re.search(r"适用于"+re.escape(office[1])+r"辖区内",literal)):
                scope, basis = "乡镇级","办事处辖区线索"
                warnings.append("请核实办事处与街道的关系，排除派驻机构、分支机构和特殊管理区")
            elif (issuer := re.search(r"本预案由([一-龥]{2,4})省[一-龥]{1,16}(?:厅|局|委员会)(?:组织)?(?:制定|编制)",literal)) and title.startswith(issuer[1]):
                scope, basis = "省级","题名与制定部门"
                warnings.append("请核对制定机关与预案适用范围")
            else:
                continue
            refs.append(dict(location=loc,line=line,endLine=end,quote=raw))
            break
    alternatives = []
    if scope=="市级" and not city and basis!="明示层级":
        # Directly addressing towns does not prove a county-level city: some prefectures do the same.
        local = []
        for loc,line,end,raw in text_spans(pages):
            text=clean(raw)
            if re.search(r"各县|县\([市区、]|县、(?:市|区)|县区(?:人民)?政府|市辖区(?:人民)?政府|区县(?:人民)?政府|各区(?:人民)?政府|县级(?:以上)?(?:人民)?政府|各区县|各市县|各市\(",text):
                local=[]
                break
            if len(local)<2 and re.search(r"各[乡镇]{1,2}(?:街|人|政|、街|\(街)|各街道办事处|镇政府\(街道",text):
                local.append(dict(location=loc,line=line,endLine=end,quote=raw))
        if len(local)==2:
            alternatives = ["市级","县级"]
            scope,basis = "","市名和直接部署乡镇的条款"
            refs.extend(local)
            warnings.append("可能为县级市或直管镇的地级市。按该版预案适用时间核对行政区划，本市职责仍按原文单列")
    if not scope:
        warnings.append("层级未确定，核对印发单位、适用范围和本级启动主体")
    if scope == "市级" and not city:
        warnings.append("市名可能对应县级市，核对行政层级和上级关系")
    if scope == "单位级":
        warnings.append("单位内部行动与属地政府响应应分别登记")
    if not tags:
        warnings.append("题名未可靠辨认专题，保留通用拆解并人工核实")
    plan_kind = next((k for k in ("总体", "综合", "专项", "部门", "现场处置") if k in title), "")
    return dict(title=title, tier=scope, tierBasis=basis, tierAlternatives=alternatives, cityReference=city,
                planKind=plan_kind, topics=list(tags),
                tierCheck=TIER_CHECKS.get(scope,"先核对预案所属主体和适用地域，再核准本级与联动职责"),
                checkPoints=tags, evidence=refs, warnings=warnings, reviewRequired=True)


# Soft wraps only within one page. Keep original newlines and the physical source span.
NEW_PART = re.compile(r"^(?:[（(][一二三四五六七八九十\d]{1,3}[）)]|[一二三四五六七八九十]{1,3}、|"
                      r"第[一二三四五六七八九十\d]+[章节]|\d{1,2}[、.．](?!\d{3})|附件|附表|图\d|表\d|[—-]\s*\d+)")
COLUMN = re.compile(r"[\u4e00-\u9fff\d]\s{3,}[\u4e00-\u9fff\d]")


def text_spans(pages):
    for loc, rows, _, _ in pages:
        if "（表格）" in loc:
            continue
        i = 0
        while i < len(rows):
            start, raw = i, rows[i]
            i += 1
            if not raw.strip() or re.search(r"[.·…]{3,}", raw):
                continue
            if loc.endswith("页"):
                if COLUMN.search(raw) or "\t" in raw:
                    continue
                while i<len(rows) and i-start<9 and len(raw)<480:
                    if i-start>=5 and not re.search(r"(?:组织|派出|召开|向|提出|启动|开展|赶赴|报请|主持|通知|发出|决定|[，、,]|级(?:应急)?响应由[^，,。；;]{0,26})\s*$",raw):
                        break
                    previous, following = rows[i-1].strip(), rows[i].strip()
                    # Word processor double spacing can separate a complete subject from its enumeration.
                    if (not following and i+1<len(rows) and i-start<=3 and
                            re.search(r"(?:本公司|本单位|本校|本市|本县|本级|[省州县市区]级)[一-龥]{0,16}$",clean(previous))
                            and re.search(r"(?:本公司|本单位|本校|本市|本县|本级|[省州县市区]级)[一-龥]{0,14}响应(?:等级|级别)?(?:由高到低|从高到低)?(?:划分为|分为|分成)",clean(previous+rows[i+1]))
                            and not NEW_PART.match(rows[i+1].strip())
                            and not COLUMN.search(rows[i+1]) and "\t" not in rows[i+1]):
                        raw += "\n"+rows[i]+"\n"+rows[i+1]
                        i += 2
                        break
                    if (not following or len(previous)<14 or previous.endswith(("。","；",";","！","？","：",":"))
                            or NEW_PART.match(following) or COLUMN.search(following) or "\t" in following
                            or re.search(r"[.·…]{3,}",following) or re.match(r"^[-—\s]*\d+[-—\s]*$", following)
                            or re.search(r"(?:响应|启动条件|应急措施|响应措施|启动程序|处置程序|组织机构)$", previous)
                            and NEW_PART.match(previous)):
                        break
                    raw += "\n"+rows[i]
                    i += 1
            yield loc, start+1, i, raw
