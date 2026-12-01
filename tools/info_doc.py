"""A guide's Info section written as a page (RiverTeal's), turned into data the app draws natively.

The page's <div id="info"> holds headings (div.mkh), cards (div.mc) with titles, paragraphs, lists, tables, pictures
and route maps (SVG: a picture with a path drawn on it). This keeps that order and those parts:

  {"doc": [{"title", "spoiler", "cards": [{"title", "sub", "blocks": [...]}]}]}

with blocks {"p": text}, {"h": text}, {"ul": [text]}, {"table": [[cell]], "head": [text]} (a cell is text, or
{"t": text, "move": key} for a move the guide links), and {"img": "info/N.webp", "w", "h"}.
Route maps are drawn by Chrome, headless, since nothing else here draws SVG paths faithfully.
"""
import base64, os, re, subprocess, tempfile
from html.parser import HTMLParser

# the tag that ends each kind of text being gathered
END = {"section": ("div",), "title": ("h3", "b"), "sub": ("div",), "h": ("div",), "ix": ("div",), "p": ("p",),
       "li": ("li",), "th": ("th",), "td": ("td",), "skip": ("summary",)}
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def info_div(html):
    """The page's <div id="info">...</div>, or None."""
    i = html.find('<div id="info"')
    if i < 0:
        return None
    depth = 0
    for m in re.compile(r"<(/?)div\b").finditer(html, i):
        depth += -1 if m.group(1) else 1
        if depth == 0:
            return html[i:m.end() + 5]
    return None


class Doc(HTMLParser):
    def __init__(self, picture, svgs):
        super().__init__(convert_charrefs=True)
        self.svgs = svgs  # the page's own SVG text, in order: the parser would lowercase clipPath and the like
        self.picture = picture  # (kind, data) -> {"img", "w", "h"} or None
        self.sections, self.card = [], None
        self.stack = []  # open tags: (tag, classes)
        self.text = None  # text being gathered: [target kind, parts]
        self.spoiler = False
        self.svg = 0  # how deep inside an <svg> the parser is: its insides were taken whole from self.svgs
        self.row = self.table = None
        self.cell_move = None

    def classes(self, attrs):
        return (dict(attrs).get("class") or "").split()

    def section(self, title):
        self.sections.append({"title": title, "spoiler": False, "cards": []})
        self.card = None

    def need_card(self):
        if not self.sections:
            self.section("")
        if self.card is None:
            self.card = {"title": "", "sub": "", "blocks": []}
            self.sections[-1]["cards"].append(self.card)
            self.sections[-1]["spoiler"] |= self.spoiler
        return self.card

    def start(self, kind):
        self.text = [kind, []]

    def handle_starttag(self, tag, attrs):
        a, cls = dict(attrs), self.classes(attrs)
        if self.svg:
            self.svg += tag == "svg"
            return
        self.stack.append((tag, cls))
        if tag == "div" and "mkh" in cls:
            self.start("section")
        elif tag == "details":
            self.spoiler = True
        elif tag == "summary":
            self.start("skip")
        elif tag == "div" and "mc" in cls:
            self.card = None
            self.need_card()
        elif tag == "h3" or (tag == "b" and self.card is not None and not self.card["title"] and self.text is None):
            self.start("title")
        elif tag == "div" and "note" in cls and self.text is None:
            self.start("sub")
        elif tag == "div" and "ixh" in cls:
            self.start("h")
        elif tag == "div" and "ix" in cls:
            self.start("ix")
        elif tag == "p" and self.text is None:
            self.start("p")
        elif tag == "ul":
            self.need_card()["blocks"].append({"ul": []})
        elif tag == "li":
            self.start("li")
        elif tag == "table":
            self.table = {"table": [], "head": []}
            self.need_card()["blocks"].append(self.table)
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell_move = None
            self.start(tag)
        elif tag == "button" and a.get("data-m") and self.text:
            self.cell_move = a["data-m"]
        elif tag == "br" and self.text:
            self.text[1].append("\n")
        elif tag == "img" and (a.get("src") or "").startswith("data:"):
            self.add_picture("img", a["src"])
        elif tag == "svg":
            self.svg = 1
            self.stack.pop()
            if self.svgs:
                self.add_picture("svg", self.svgs.pop(0))

    def handle_startendtag(self, tag, attrs):
        if self.svg:
            return
        self.handle_starttag(tag, attrs)
        if self.stack and not self.svg:
            self.stack.pop()

    def handle_endtag(self, tag):
        if self.svg:
            self.svg -= tag == "svg"
            return
        opened = self.stack.pop() if self.stack else (tag, [])
        if tag == "span" and self.text and self.text[0] == "ix":
            self.text[1].append(" ")  # "1." then the place: the page spaces them with CSS
        if self.text and tag in END[self.text[0]]:
            kind, parts = self.text
            s = re.sub(r"[ \t]+", " ", "".join(parts)).strip()
            self.text = None
            if kind == "section":
                self.section(re.sub(r"\s*spoilers$", "", s))
            elif kind == "title":
                self.need_card()["title"] = s
            elif kind == "sub":
                self.need_card()["sub"] = s
            elif kind in ("p", "h") and s:
                self.need_card()["blocks"].append({kind: s})
            elif kind == "ix" and s:
                blocks = self.need_card()["blocks"]
                if not blocks or "ul" not in blocks[-1] or blocks[-1].get("ix") is None:
                    blocks.append({"ul": [], "ix": True})
                blocks[-1]["ul"].append(s)
            elif kind == "li":
                blocks = self.need_card()["blocks"]
                if not blocks or "ul" not in blocks[-1]:
                    blocks.append({"ul": []})
                blocks[-1]["ul"].append(s)
            elif kind == "th" and self.table is not None:
                self.table["head"].append(s)
            elif kind == "td" and self.row is not None:
                self.row.append({"t": s, "move": self.cell_move} if self.cell_move else s)
        if tag == "tr" and self.row is not None:
            if self.row:
                self.table["table"].append(self.row)
            self.row = None
        elif tag == "table":
            self.table = None
        elif tag == "div" and "mc" in opened[1]:
            self.card = None
        elif tag == "details":
            self.spoiler = False

    def handle_data(self, data):
        if self.svg:
            return
        if self.text and self.text[0] != "skip":
            self.text[1].append(data)

    def add_picture(self, kind, data):
        pic = self.picture(kind, data)
        if pic:
            self.need_card()["blocks"].append(pic)


def from_sections(info):
    """A guide's Info given as data sections (Lazarus: [{"k", "t", "b": [{"p"} / {"h"} / {"ul"} / {"tb": rows}]}])
    -> the same {"doc": [...]} a written page gives, one untitled card per section; a table's first row is its head."""
    doc = []
    for s in info:
        blocks = []
        for b in s.get("b") or []:
            if "tb" in b:
                rows = b["tb"] or [[]]
                blocks.append({"table": rows[1:], "head": rows[0]})
            elif any(k in b for k in ("p", "h", "ul")):
                blocks.append(b)
        doc.append({"title": s.get("t", ""), "spoiler": False, "cards": [{"title": "", "sub": "", "blocks": blocks}]})
    return {"doc": doc}


def build(html, dest):
    """Writes info/*.png into dest and returns {"doc": [...]}, or None when the page has no written Info section."""
    div = info_div(html)
    if not div or 'class="mkh"' not in div:
        return None
    os.makedirs(os.path.join(dest, "info"), exist_ok=True)
    count = [0]

    def picture(kind, data):
        """Saves one picture as info/N.webp (lossy: the route maps are big, and look the same)."""
        n = count[0]
        out = os.path.join(dest, "info", f"{n}.webp")
        with tempfile.TemporaryDirectory() as tmp:
            if kind == "img":
                m = re.match(r"data:image/(\w+);base64,(.*)", data, re.S)
                if not m:
                    return None
                src = os.path.join(tmp, "in." + m.group(1))
                open(src, "wb").write(base64.b64decode(m.group(2)))
            else:
                vb = re.search(r'viewBox="0 0 (\d+(?:\.\d+)?) (\d+(?:\.\d+)?)"', data)
                if not vb or not os.path.exists(CHROME):
                    return None
                w, h = int(float(vb.group(1))), int(float(vb.group(2)))
                page, src = os.path.join(tmp, "map.svg"), os.path.join(tmp, "map.png")
                open(page, "w", encoding="utf-8").write(data.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1))
                subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={tmp}/p",
                                f"--screenshot={src}", f"--window-size={w},{h}", "--default-background-color=00000000",
                                "file://" + page], check=True, capture_output=True, timeout=120)
            subprocess.run(["magick", src, "-quality", "90", out], check=True)
            size = subprocess.run(["magick", "identify", "-format", "%w %h", out], check=True, capture_output=True, text=True).stdout.split()
        count[0] += 1
        return {"img": f"info/{n}.webp", "w": int(size[0]), "h": int(size[1])}

    doc = Doc(picture, [m.group(0) for m in re.finditer(r"<svg\b.*?</svg>", div, re.S)])
    doc.feed(div)
    return {"doc": [s for s in doc.sections if s["cards"]]}


if __name__ == "__main__":  # self-check on a small page
    page = ('<div id="info" hidden><div class="mkh" id="a">Overview</div><div class="mc"><h3>About</h3><p>One &amp; two.</p>'
            '<ul><li>A</li><li>B</li></ul></div><div class="mkh">Tips <span class="n">spoilers</span></div>'
            '<details class="spoil"><summary>Tap</summary><div class="mc lk"><b>Shop</b><div class="note">City</div>'
            '<table><tr><th>Move</th><th>Area</th></tr><tr><td><button data-m="m30">Body Slam</button></td><td>Fields</td>'
            '</tr></table></div></details></div>')
    with tempfile.TemporaryDirectory() as tmp:
        d = build(page, tmp)["doc"]
    assert [s["title"] for s in d] == ["Overview", "Tips"], d
    assert d[0]["cards"][0] == {"title": "About", "sub": "", "blocks": [{"p": "One & two."}, {"ul": ["A", "B"]}]}, d[0]
    assert d[1]["spoiler"] and d[1]["cards"][0]["title"] == "Shop" and d[1]["cards"][0]["sub"] == "City", d[1]
    assert d[1]["cards"][0]["blocks"][0] == {"table": [[{"t": "Body Slam", "move": "m30"}, "Fields"]], "head": ["Move", "Area"]}
    s = from_sections([{"k": "a", "t": "Tips", "b": [{"p": "Hi"}, {"tb": [["A", "B"], ["1", "2"]]}, {"ul": ["x"]}]}])["doc"]
    assert s == [{"title": "Tips", "spoiler": False, "cards": [{"title": "", "sub": "", "blocks": [
        {"p": "Hi"}, {"table": [["1", "2"]], "head": ["A", "B"]}, {"ul": ["x"]}]}]}], s
    print("info_doc ok")
