"""Locate explicit jurisdiction clues for review. Never change workflow scope or grant authority."""
import re
from unicodedata import normalize

from rules import RANK_SERIES, LEVELS, RANK_TOKEN, declared_ranks

RANKS = re.compile(rf"({RANK_SERIES})(?:应急)?响应")
ACTOR = (r"(?:事发地|当地|本)?(?:国家|国务院|自治区|省|市|州|县|区|乡镇)"
         r"(?:\([区县市]\))?(?:(?:人民)?政府|级|委|[^,。;、]{0,13}?(?:指挥机构|指挥部|防指|领导小组|应急委))")
BEFORE = re.compile(rf"({ACTOR})(?:批准|决定|宣布|应当|应|立即|分别|负责|组织|直接|按程序){{0,3}}启动(?:本级|[省市州县区]级)?$")
AFTER = re.compile(rf"^,?(?:原则上)?(?:由|经)({ACTOR})(?=.{{0,20}}(?:启动|决定|批准|组织实施|负责|统筹|组织应对))")
LOCAL = re.compile(r"启动([省市州县区])级$")
DECLARATION = re.compile(r"((?:省|州|市|县|区)级)(?:层面)?[^,;。]{0,12}?(?:应急)?响应(?:级别|等级)?(?:由|一般|原则上|分为|设定|划分)")
TIER = {"省": "省级", "州": "州级", "市": "市级", "县": "县级", "区": "县级",
        "自治区": "省级", "国家": "国家级", "国务院": "国家级", "乡镇": "乡镇级"}


def review_scope(pages, result):
    meta = result["metadata"]
    home = meta["planLevel"]
    if re.match(r"^(北京|天津|上海|重庆)市", meta["planName"]) and home == "省级":
        home = "市级"
    clues = []
    for loc, rows, _, _ in pages:
        if "（表格）" in loc:
            continue
        for number, raw in enumerate(rows, 1):
            text = re.sub(r"\s", "", normalize("NFKC", raw))
            if "响应" not in text:
                continue
            for clause in re.split("[。;]", text):
                matches = []
                declaration = DECLARATION.search(clause)
                if declaration and (ranks := declared_ranks(clause[declaration.start():])):
                    matches.append((declaration[1], ranks, "分级表述"))
                for rank in RANKS.finditer(clause):
                    left, right = clause[:rank.start()], clause[rank.end():]
                    if re.search(r"不启动$|建议启动$|提请启动$|拟启动$", left) or re.match(r"建议|后|以来|期间", right):
                        continue
                    following = AFTER.match(right)
                    actor = following or BEFORE.search(left[-35:]) or LOCAL.search(left)
                    if actor and not following and re.search(
                            r"(?:督促|指导|要求|建议|请求|报请|提请|协助|配合|[省市州县区]、)$", left[:-len(actor[0])]):
                        continue
                    if actor and not re.search("会同|报请|建议|提请|督促|指导|协助|启动|响应|上报|报送|同时|协调", actor[1]):
                        ranks = [LEVELS[r] for r in re.findall(RANK_TOKEN, rank[1])]
                        matches.append((actor[1], ranks, "启动或组织表述"))
                for subject, ranks, kind in matches:
                    admin = re.search("国务院|国家|自治区|乡镇|[省市州县区]", subject)[0]
                    tier = TIER[admin]
                    relation = "待核" if not home else "本级" if tier == home else "其他层级"
                    clue = dict(levels=ranks, subject=subject, relation=relation, kind=kind,
                                location=loc, line=number, quote=raw)
                    if clue not in clues:
                        clues.append(clue)
    local = {r for c in clues if c["relation"] == "本级" for r in c["levels"]}
    other = {r for c in clues if c["relation"] == "其他层级" for r in c["levels"]}
    return dict(localCandidates=sorted(local), otherCandidates=sorted(other),
                sharedOrConflicting=sorted(local & other), clues=clues, reviewRequired=True,
                note="仅列原文明确关联的层级线索。空白不等于无权，同级别可能多级联动。请核对决定主体、启动条件和辖区。")
