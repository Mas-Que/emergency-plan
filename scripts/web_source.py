"""Read a saved government article as inert text. Never execute scripts or follow links."""
from html.parser import HTMLParser
import re

from documents import MAX_TEXT


class Article(HTMLParser):
    blocks = set("p div section article li br tr td th h1 h2 h3 h4 h5 h6 center blockquote hr".split())
    omit = set("script style noscript nav footer form svg iframe template".split())

    def __init__(self):
        super().__init__()
        self.skip = self.table = 0
        self.buf, self.lines, self.info = [], [], {}

    def flush(self):
        line = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        self.buf.clear()
        if line:
            self.lines.append((line, bool(self.table)))

    def handle_starttag(self, tag, attrs):
        if tag in self.omit:
            self.skip += 1
        if self.skip:
            return
        attr = dict(attrs)
        if tag == "meta":
            key = (attr.get("name") or "").lower()
            if key in ("articletitle", "pubdate", "publishtime", "publishdate", "contenttitle"):
                self.info[key] = (attr.get("content") or "").strip()
        if tag in self.blocks or tag in ("table", "title"):
            self.flush()
        if tag == "table":
            self.table += 1

    def handle_endtag(self, tag):
        if tag in self.omit:
            self.skip = max(0, self.skip - 1)
        if self.skip:
            return
        if tag == "title":
            self.info["title"] = "".join(self.buf).strip()
            self.buf.clear()
        if tag in self.blocks or tag == "table":
            self.flush()
        if tag == "table":
            self.table = max(0, self.table - 1)

    def handle_data(self, data):
        if not self.skip:
            self.buf.append(data)


def read_web(path):
    if path.stat().st_size > 12 * 1024 * 1024:
        raise ValueError("网页超过 12 MB")
    raw = path.read_bytes()
    try:
        html = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        html = raw.decode("gb18030")
    article = Article()
    article.feed(html)
    article.close()
    article.flush()
    lines = article.lines
    if sum(len(s) for s, _ in lines) > MAX_TEXT or len(lines) > 20000:
        raise ValueError("网页正文超出处理上限")
    info = article.info
    title = info.get("articletitle") or info.get("contenttitle") or info.get("title", "")
    # Locate the start of the actual text after a possible notice, navigation or contents.
    start = next((i for i, (s, _) in enumerate(lines)
                  if re.fullmatch(r"(?:第[一1]章|[一1][、.．]?|1\.1)?(?:总则|总纲|编制目的|制定目的|工作目标|适用范围)",
                                  re.sub(r"\s", "", s))), None)
    if start is None:
        start = next((i for i, (s, _) in enumerate(lines) if len(s) > 50 and "预案" in s), 0)
    end = next((i for i, (s, _) in enumerate(lines) if i > start + 10 and re.match(
        r"^(?:扫一扫在手机|分享到[：:]|网站地图|主办[：单位]|上一篇[：:]|下一篇[：:]|关闭窗口|相关阅读[：:]?$|相关解读[：:]?$)", s)), len(lines))
    lines = lines[start:end]
    text = "".join(s for s, _ in lines)
    has_response = re.search("应急响应|响应分级|应急处置|先期处置|分级响应|应急救援", text)
    if not has_response and re.search(r"(?:村|社区|街道|乡|镇).{0,35}预案",title):
        # Some grassroots plans describe warning, evacuation and feedback without a formal response rank.
        start = next((i for i,(s,t) in enumerate(lines) if not t and re.fullmatch(
            r"[一1][、.．]\s*(?:基本情况|基本概况|辖区概况|总则|编制目的)",s)),0)
        lines = lines[start:]
        text = "".join(s for s, _ in lines)
        body = "".join(s for s,table in lines if not table)
        has_response = (len(body)>=800 and re.search("预警[和与及]响应|预警信息发布|预警传递",body)
                        and re.search("人员转移|转移安置|组织撤离|组织疏散|转移避险",body)
                        and re.search("信息反馈|信息报送|上报|巡查|抢险救援",body))
    if len(text) < 800 or "预案" not in title + text[:1500] or not has_response:
        raise ValueError("未识别到足够的预案正文，请核对是否为通知、解读或仅有附件的页面")
    if re.search("政策解读|图解|一图读懂|征求意见|预案演练|应急预案管理办法", title):
        raise ValueError("疑似解读、草案或管理文件，请提供预案正文")
    if sum(len(s) for s, table in lines if table) > len(text) * .8:
        raise ValueError("网页主要使用表格排版，请逐列复核后另取原件")
    pages = []
    for n, (line, table) in enumerate(lines, 1):
        marker = "（表格）" if table else ""
        issue = "网页表格需逐列核对" if table and (n == 1 or not lines[n-2][1]) else None
        pages.append((f"网页第 {n} 段{marker}", [line], issue, []))
    return title, pages, info
