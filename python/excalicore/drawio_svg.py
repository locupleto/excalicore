"""The draw.io look as plain SVG: ``render()`` turns an ``mxfile`` into the ``.drawio.svg`` draw.io's
own export would make, in presentation attributes only, so Word, wikis and browsers draw the same picture.

Word-safe means: no ``<style>``, no ``foreignObject``, no ``<marker>``, no filters, no ``<use>``.
Arrowheads are paths, text is wrapped here (draw.io's label engine is not available to a reader),
and the root's ``content`` attribute keeps the ``mxfile`` so draw.io reopens the picture as the diagram.

Pure: no I/O, no framework. ``Diagram.to_svg()`` in :mod:`excalicore.drawio` calls ``render``.

Lifted, with the maths unchanged, from three kits that were each checked against draw.io's own
export (by raster overlay; today's evidence is ``corpus/drawio/refs`` and its tests):

- the BPMN kit (``bpmndraw``, commit 2162a68): the connector router (OrthConnector, ElbowConnector,
  SegmentConnector, perimeters, V8 fdlibm maths), the harvested arrowhead, marker and BPMN
  event/task/gateway layer templates (``_SVG_PACKED``), the half-pixel convention and shape turning;
- the C4 kit (``c4draw``): the Helvetica glyph-width text engine, HTML label to wrapped runs, the
  arc-hop line drawing, cylinder3, person, browser and mobile container shapes;
- the ArchiMate kit (``amdraw``): the ArchiMate 3 box, icon and technology-shape painters. Its icons
  are ports of draw.io's mxArchiMate3 shapes (Apache-2.0); the rules derived from Archi are MIT,
  credited in that kit.

Shapes draw.io has no counterpart for in this module are drawn as the plain rectangle, ellipse or
path their style names. Fonts are measured with Helvetica widths, not the system font, so a label
may break a word earlier or later than a browser would; text placement is within about a pixel.
"""

from __future__ import annotations

import base64
import bisect
import json
import math
import re
import struct
import unicodedata
import xml.etree.ElementTree as ET
import zlib
from html.parser import HTMLParser

SVG_NS = "http://www.w3.org/2000/svg"

# ---- SVG export (draw.io look, SVG 1.1 presentation attributes only) ------------
# Helvetica advance widths (1/1000 em) for ASCII 32..126, regular and bold.
_W_REG = ([278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278]
          + [556] * 10 + [278, 278, 584, 584, 584, 556, 1015]
          + [667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667,
             778, 722, 667, 611, 722, 667, 944, 667, 667, 611]
          + [278, 278, 278, 469, 556, 333]
          + [556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556,
             556, 333, 500, 278, 556, 500, 722, 500, 500, 500]
          + [334, 260, 334, 584])
_W_BOLD = ([278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278]
           + [556] * 10 + [333, 333, 584, 584, 584, 611, 975]
           + [722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778, 667,
              778, 722, 667, 611, 722, 667, 944, 667, 667, 611]
           + [333, 278, 333, 584, 556, 333]
           + [556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611, 611,
              611, 389, 556, 333, 611, 556, 778, 556, 556, 500]
           + [389, 280, 389, 584])
_W_ODD = {"–": 556, "—": 1000, "…": 1000, "’": 222, "‘": 222,
          "“": 333, "”": 333, "•": 350, "€": 556, "×": 584,
          "→": 1000, " ": 278, "°": 400, "·": 278}
# cylinder3, harvested from draw.io's own SVG export (see svg-c4/gen_templates.py): x as a
# fraction of the width, y in units of `size`, measured from the top ("t") or the bottom ("b").
_CYL_MAIN = ['M', (0.0, ('t', 1.0)), 'C', (0.0, ('t', 0.448)), (0.22387, ('t', 0.0)), (0.5, ('t', 0.0)), 'C', (0.63263, ('t', 0.0)), (0.75979, ('t', 0.1053)), (0.85354, ('t', 0.2927)), 'C', (0.94733, ('t', 0.4807)), (1.0, ('t', 0.7347)), (1.0, ('t', 1.0)), 'L', (1.0, ('b', 1.0)), 'C', (1.0, ('b', 0.448)), (0.77613, ('b', 0.0)), (0.5, ('b', 0.0)), 'C', (0.22387, ('b', 0.0)), (0.0, ('b', 0.448)), (0.0, ('b', 1.0)), 'Z']
_CYL_RIM = ['M', (1.0, 1.0), 'C', (1.0, 1.552), (0.77613, 2.0), (0.5, 2.0), 'C', (0.22387, 2.0), (0.0, 1.552), (0.0, 1.0)]
_LINE = 1.2          # draw.io's CSS line-height
_BASE = 0.917        # distance from a line's top to its baseline, in font sizes
_NAMED_SIZES = {"1": 10, "2": 13, "3": 16, "4": 18, "5": 24, "6": 32, "7": 48}
_BLOCKS = {"div", "p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "ul", "ol", "table", "tr",
           "blockquote", "pre", "section", "center"}
_HEADS = {"h1": 2.0, "h2": 1.5, "h3": 1.17, "h4": 1.0, "h5": 0.83, "h6": 0.67}


def _cw(ch, bold):
    o = ord(ch)
    if 32 <= o < 127:
        return (_W_BOLD if bold else _W_REG)[o - 32]
    if ch in _W_ODD:
        return _W_ODD[ch]
    if o < 0x250:
        base = unicodedata.normalize("NFD", ch)[0]
        if 32 <= ord(base) < 127:
            return (_W_BOLD if bold else _W_REG)[ord(base) - 32]
        return 556
    return 1000 if o >= 0x2E80 else 556


def _tw(text, size, bold=False):
    return sum(_cw(ch, bold) for ch in text) * size / 1000.0


def _n(v):
    if v != v or v in (float("inf"), float("-inf")):
        return "0"      # a number that is not one never reaches the picture
    s = "%.2f" % v
    s = s.rstrip("0").rstrip(".") if "." in s else s
    return "0" if s in ("-0", "") else s


_LIMIT = 1e9    # no coordinate, size or width beyond this is a drawing; it is a mistake


def _f(v, default=0.0):
    """A style or geometry number: the default for anything that is not a finite number, and
    never beyond +-1e9 (NaN, Infinity and 1e308 would otherwise reach the output or the maths)."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    if f != f or f in (float("inf"), float("-inf")):
        return default
    return max(-_LIMIT, min(_LIMIT, f))


_HEX_RE = re.compile(r"#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\Z")
_N = r"(?:\d+\.?\d*|\.\d+)%?"
_RGB_RE = re.compile(r"rgba?\(\s*(" + _N + r")[\s,]+(" + _N + r")[\s,]+(" + _N + r")(?:[\s,/]+(" + _N + r"))?\s*\)\Z", re.I)


def _colour_a(v, default=None):
    """A draw.io colour as SVG 1.1: (paint, alpha). The paint is a #rrggbb, #rgb or colour name (None
    for 'none'); alpha is None or 0..1, taken from rgba() and #rrggbbaa, which SVG 1.1 has no notation
    for. Anything that is not a colour (a bad hex, url(...), a script) is the default."""
    if v is None:
        return default, None
    v = v.strip()
    if v == "" or v in ("default", "inherit"):
        return default, None
    if v.lower() in ("none", "transparent"):
        return None, None
    if _HEX_RE.match(v):
        h = v[1:]
        if len(h) in (3, 4):
            h = "".join(ch * 2 for ch in h)
        if len(h) == 8:
            return "#" + h[:6].lower(), int(h[6:], 16) / 255.0
        return v.lower() if len(v) == 7 else v, None
    m = _RGB_RE.match(v)
    if m:
        def chan(t):
            x = float(t[:-1]) * 2.55 if t.endswith("%") else float(t)
            return min(255, max(0, int(round(x))))
        r, g, b = (chan(m.group(i)) for i in (1, 2, 3))
        al = None
        if m.group(4) is not None:
            t = m.group(4)
            al = float(t[:-1]) / 100.0 if t.endswith("%") else float(t)
            al = min(1.0, max(0.0, al))
            al = None if al >= 1.0 else al
        return "#%02x%02x%02x" % (r, g, b), al
    if re.match(r"^[A-Za-z]+\Z", v):
        return v, None
    return default, None


def _colour8(v, default=None):
    """Like _colour, but a colour with alpha keeps it as #rrggbbaa (text runs carry paint and alpha
    together; _text_paint splits them again)."""
    paint, al = _colour_a(v, default)
    if paint and al is not None and re.fullmatch(r"#[0-9a-f]{6}", paint):
        return paint + "%02x" % int(round(al * 255))
    return paint


def _text_paint(c):
    """(fill, fill-opacity or None) of a run colour."""
    c = c or "#000000"
    if re.fullmatch(r"#[0-9a-fA-F]{8}", c):
        return c[:7], round(int(c[7:], 16) / 255.0, 3)
    return c, None


def _colour(v, default=None):
    """An SVG colour from a draw.io style value (None for 'none'); its alpha, if any, is _colour_a's."""
    return _colour_a(v, default)[0]


class _Html(HTMLParser):
    """An HTML label as lines of styled runs: (text, size, bold, italic, underline, colour)."""

    def __init__(self, base):
        HTMLParser.__init__(self, convert_charrefs=True)
        self.stack = [dict(base)]
        self.lines, self.cur = [], None

    def _new(self):
        if self.cur is None:
            self.cur = []
        return self.cur

    def flush(self):
        if self.cur is not None:
            runs = [r for r in self.cur if r[0]]
            if runs:
                runs[0] = (runs[0][0].lstrip(" "),) + runs[0][1:]
                runs[-1] = (runs[-1][0].rstrip(" "),) + runs[-1][1:]
                runs = [r for r in runs if r[0]]
            if runs:
                self.lines.append({"runs": runs, "align": self.cur_align})
        self.cur = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        top = dict(self.stack[-1])
        if tag == "br":
            if self.cur is None:
                self.lines.append({"runs": [], "align": top.get("align")})
            else:
                self.flush()
            return
        if tag in _BLOCKS:
            self.flush()
        if tag in ("b", "strong") or tag in _HEADS:
            top["bold"] = True
        if tag in _HEADS:
            top["size"] = top["size"] * _HEADS[tag]
        if tag in ("i", "em"):
            top["italic"] = True
        if tag == "u":
            top["ul"] = True
        if tag == "font":
            if a.get("color"):
                top["color"] = _colour8(a["color"], top["color"])
            if a.get("size") in _NAMED_SIZES:
                top["size"] = _NAMED_SIZES[a["size"]]
            if a.get("face"):
                top["face"] = a["face"].split(",")[0].strip(" '\"")
        if tag == "center":
            top["align"] = "center"
        if a.get("align") in ("left", "center", "right"):
            top["align"] = a["align"]
        for part in (a.get("style") or "").split(";"):
            if ":" not in part:
                continue
            k, v = [s.strip() for s in part.split(":", 1)]
            v = v.lower() if k != "font-family" and k != "color" else v
            if k == "font-size":
                m = re.match(r"([\d.]+)\s*(px|pt|em)?", v)
                if m:
                    n = _f(m.group(1), top["size"])
                    top["size"] = n * (1.333 if m.group(2) == "pt" else
                                       top["size"] if m.group(2) == "em" else 1)
            elif k == "color":
                top["color"] = _colour8(v, top["color"])
            elif k == "font-weight":
                top["bold"] = v in ("bold", "bolder", "600", "700", "800", "900")
            elif k == "font-style":
                top["italic"] = v == "italic"
            elif k == "text-decoration" or k == "text-decoration-line":
                top["ul"] = "underline" in v
            elif k == "text-align" and v in ("left", "center", "right"):
                top["align"] = v
            elif k == "font-family":
                top["face"] = v.split(",")[0].strip(" '\"")
        self.stack.append(top)
        self.stack[-1]["_tag"] = tag

    def handle_endtag(self, tag):
        if tag == "br":
            return
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].get("_tag") == tag:
                del self.stack[i:]
                break
        if tag in _BLOCKS:
            self.flush()

    def handle_data(self, data):
        st = self.stack[-1]
        text = re.sub(r"[ \t\r\n\f]+", " ", data)
        if not text:
            return
        if self.cur is None:
            self.cur_align = st.get("align")
            if text.strip(" ") == "":          # a non-breaking space is a real (blank) line
                return
        self._new().append((text, st["size"], st["bold"], st["italic"], st["ul"],
                            st["color"], st.get("face")))
        if not hasattr(self, "cur_align") or self.cur_align is None:
            self.cur_align = st.get("align")


def _html_lines(value, html, base, nl2br=True):
    """Lines (dicts with runs and align) of a label; runs are
    (text, size, bold, italic, underline, colour, face)."""
    if value is None or value == "":
        return []
    if not html:
        out = []
        for part in str(value).replace("\r", "").split("\n"):
            out.append({"runs": [(part, base["size"], base["bold"], base["italic"], base["ul"],
                                  base["color"], base.get("face"))]
                        if part.strip(" \u00a0\t") else [], "align": None})
        return out
    p = _Html(base)
    p.cur_align = None
    try:
        p.feed(str(value).replace("\r", "").replace("\n", "<br>") if nl2br else str(value))
        p.close()
    except Exception:
        p.lines = [{"runs": [(re.sub(r"<[^>]*>", "", str(value)), base["size"], base["bold"],
                              base["italic"], base["ul"], base["color"], base.get("face"))],
                    "align": None}]
        p.cur = None
    p.flush()
    return p.lines


def _is_cjk(ch):
    o = ord(ch)
    return (0x2E80 <= o <= 0x9FFF or 0xAC00 <= o <= 0xD7AF or 0xF900 <= o <= 0xFAFF
            or 0xFF00 <= o <= 0xFFEF or 0x20000 <= o <= 0x3FFFF)


def _word_tokens(runs):
    """The break units of a line: ('s', pieces) for a run of spaces, ('w', pieces) for a word. A word
    runs on across styled runs (so <b>he</b>llo is one word), and breaks after every CJK character,
    which browsers may break between."""
    toks, cur, kind, prev = [], [], None, None
    for r in runs:
        for ch in r[0]:
            k = "s" if ch == " " else "w"
            if cur and (k != kind or (k == "w" and (_is_cjk(ch) or _is_cjk(prev)))):
                toks.append((kind, cur))
                cur = []
            kind, prev = k, ch
            if cur and cur[-1][1] is r:
                cur[-1] = (cur[-1][0] + ch, r)
            else:
                cur.append((ch, r))
    if cur:
        toks.append((kind, cur))
    return toks


def _wrap_runs(runs, width):
    """Break one line of runs into lines no wider than `width` (None: do not wrap)."""
    if width is None:
        return [runs]
    lines, cur, cw = [], [], 0.0

    def close():
        while cur and cur[-1][0].strip() == "":
            cur.pop()
        lines.append(list(cur))
        del cur[:]

    for kind, pieces in _word_tokens(runs):
        w = sum(_tw(t, r[1], r[2]) for t, r in pieces)
        if kind == "s":
            if cur:
                cur.extend(pieces)
                cw += w
            continue
        if cur and cw + w > width + 0.01:
            close()
            cw = 0.0
        cur.extend(pieces)
        cw += w
    if cur or not lines:
        close()
    out = []
    lines = [ln for ln in lines if ln] or [[]]
    for ln in lines:
        merged = []
        for text, r in ln:
            if merged and merged[-1][1] is r:
                merged[-1] = (merged[-1][0] + text, r)
            else:
                merged.append((text, r))
        out.append([(t,) + r[1:] for t, r in merged])
    return out


def _family(name):
    """The font-family value for a draw.io font name: the name first (quoted when it holds a
    space), then the stack SVG renderers fall back on."""
    stack = "Helvetica, Arial, sans-serif"
    f = (name or "").split(",")[0].strip(" '\"")
    if not f or f.lower() in ("helvetica", "arial"):
        return stack
    return ("'%s', " % f if " " in f else "%s, " % f) + stack


def _poly_path(pts, r, close=True):
    """mxShape.addPoints: a path through pts with rounded corners (quadratic curves of reach r),
    ported with its quirks: a closed path starts at the middle of its last side, so the first corner's
    incoming reach is at most a quarter of that side."""
    pts = [tuple(p) for p in pts]
    if r <= 0 or len(pts) < 3:
        return "M" + "L".join("%s,%s" % (_n(px), _n(py)) for px, py in pts) + ("Z" if close else "")
    last = pts[-1]
    b = list(pts)
    if close:
        b.insert(0, ((last[0] + b[0][0]) / 2.0, (last[1] + b[0][1]) / 2.0))
    n_b = len(b)
    cur = b[0]
    d = ["M%s,%s" % (_n(cur[0]), _n(cur[1]))]
    k = 1
    end = n_b if close else n_b - 1
    while k < end:
        g = b[k % n_b]
        mx, my = cur[0] - g[0], cur[1] - g[1]
        if mx != 0 or my != 0:
            n = math.hypot(mx, my)
            q = min(r, n / 2.0) / n
            d.append("L%s,%s" % (_n(g[0] + mx * q), _n(g[1] + my * q)))
            nxt = b[(k + 1) % n_b]
            while k < n_b - 2 and round(nxt[0] - g[0] + 1e-9) == 0 and round(nxt[1] - g[1] + 1e-9) == 0:
                nxt = b[(k + 2) % n_b]
                k += 1
            mx, my = nxt[0] - g[0], nxt[1] - g[1]
            n = max(1.0, math.hypot(mx, my))
            q = min(r, n / 2.0) / n
            ex, ey = g[0] + mx * q, g[1] + my * q
            d.append("Q%s,%s %s,%s" % (_n(g[0]), _n(g[1]), _n(ex), _n(ey)))
            g = (ex, ey)
        else:
            d.append("L%s,%s" % (_n(g[0]), _n(g[1])))
        cur = g
        k += 1
    d.append("Z" if close else "L%s,%s" % (_n(last[0]), _n(last[1])))
    return "".join(d)


# draw.io's default stylesheet (styles/default.xml): what a bare named style in a cell's style adds,
# apart from `shape` and `perimeter`, which the shape tables below know
_NAMED_STYLES = {
    "text": {"align": "left", "verticalAlign": "top"},
    "label": {"fontStyle": "1", "align": "left", "verticalAlign": "middle", "spacing": "2",
              "spacingLeft": "52", "rounded": "1"},
    "swimlane": {"fontSize": "12", "fontStyle": "1", "startSize": "23"},
    "group": {"verticalAlign": "top"},
    "line": {"strokeWidth": "4", "verticalAlign": "top", "spacingTop": "8", "labelBackgroundColor": "default"},
    "image": {"verticalAlign": "top", "verticalLabelPosition": "bottom", "labelBackgroundColor": "default"},
}


def _stylemap(style):
    d = {}
    named = []
    for part in (style or "").split(";"):
        part = part.strip()
        if not part:
            continue
        if "=" in part:
            k, v = part.split("=", 1)
            d[k.strip()] = v.strip()
        else:
            d.setdefault("_base", part)
            named.append(part)
    for part in named:
        for k, v in _NAMED_STYLES.get(part, {}).items():
            d.setdefault(k, v)
    # numbers SVG cannot hold are ignored (the cell keeps its default), never dropped or emitted
    for k in ("strokeWidth", "fontSize"):
        if k in d and not (_f(d[k], -1.0) >= 0.0 and d[k] != ""):
            del d[k]
    if "dashPattern" in d:
        toks = [t for t in re.split(r"[\s,]+", d["dashPattern"]) if _f(t, -1.0) >= 0.0 and t != ""]
        if toks and any(_f(t) > 0 for t in toks):
            d["dashPattern"] = " ".join(toks)
        else:
            del d["dashPattern"]
    return d




def _sty(style):
    d = _stylemap(style)
    d.pop("_base", None)
    return d


def _place_geo(g, pbox):
    """Absolute (x, y, w, h) of an mxGeometry inside a parent whose absolute box is pbox
    (None: top level). Relative geometry is a fraction of the parent plus its offset."""
    if g is None:
        return (pbox[0], pbox[1], 0.0, 0.0) if pbox else (0.0, 0.0, 0.0, 0.0)

    def num(v):
        return _f(v, 0.0)
    # draw.io paints nothing for a negative extent, and SVG has no negative sizes: such a box has none
    x, y, w, h = num(g.get("x")), num(g.get("y")), max(0.0, num(g.get("width"))), max(0.0, num(g.get("height")))
    px, py, pw, ph = pbox if pbox else (0.0, 0.0, 0.0, 0.0)
    if g.get("relative") == "1" and pbox:
        ox = oy = 0.0
        for pt in g.findall("mxPoint"):
            if pt.get("as") == "offset":
                ox, oy = num(pt.get("x")), num(pt.get("y"))
        return (px + x * pw + ox, py + y * ph + oy, w, h)
    return (px + x, py + y, w, h)



def _fx(v):
    v = float(v)
    if v != v or v in (float("inf"), float("-inf")):
        return "0"
    v = round(v, 2)
    return str(int(v)) if v == int(v) else ("%.2f" % v).rstrip("0").rstrip(".")



def _sv_dash(st, sw):
    if st.get("dashed") != "1":
        return None
    toks = []
    k = 1.0 if st.get("fixDash") == "1" else max(sw, 1.0)    # fixDash: the pattern is in pixels
    for t in re.split(r"[\s,]+", (st.get("dashPattern") or "3 3").strip()):
        try:
            toks.append(float(t) * k)
        except ValueError:
            pass
    toks = toks or [3.0, 3.0]
    if len(toks) % 2:
        toks = toks * 2
    return " ".join(_fx(t) for t in toks)


def _sv_colour(v, default):
    """Paint of a BPMN primitive: SVG 1.1 colours only (the alpha is _sv_alpha's)."""
    return _colour_a(v, default)[0] or "none"


def _sv_alpha(v):
    return _colour_a(v, None)[1]


_HELV = (278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
         556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
         1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
         667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
         333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
         556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584)



# ---- draw.io's connector routers (ported from mxEdgeStyle / mxGraphView in draw.io's own JS) --------
# Straight, ElbowConnector, SideToSide, TopToBottom, OrthConnector (orthogonalEdgeStyle) and
# SegmentConnector, with draw.io's terminal-point rules (port constraints, floating ends on the perimeter,
# rotation, orthogonal projection). Scale is 1 and the origin 0, as in an export.

_DM_W, _DM_N, _DM_S, _DM_E, _DM_ALL = 1, 2, 4, 8, 15
_ORTH_PATTERNS = (
    ((513, 2308, 2081, 2562), (513, 1090, 514, 2184, 2114, 2561), (513, 1090, 514, 2564, 2184, 2562),
     (513, 2308, 2561, 1090, 514, 2568, 2308)),
    ((514, 1057, 513, 2308, 2081, 2562), (514, 2184, 2114, 2561), (514, 2184, 2562, 1057, 513, 2564, 2184),
     (514, 1057, 513, 2568, 2308, 2561)),
    ((1090, 514, 1057, 513, 2308, 2081, 2562), (2114, 2561), (1090, 2562, 1057, 513, 2564, 2184),
     (1090, 514, 1057, 513, 2308, 2561, 2568)),
    ((2081, 2562), (1057, 513, 1090, 514, 2184, 2114, 2561), (1057, 513, 1090, 514, 2184, 2562, 2564),
     (1057, 2561, 1090, 514, 2568, 2308)))
_DIR_VECTORS = ((-1, 0), (0, -1), (1, 0), (0, 1), (-1, 0), (0, -1), (1, 0))


# ==== draw.io's connector routing, ported (self-contained from here to `_svg_route`, the Diagram glue):
#      V8 maths, JavaScript style values, perimeters, connection points, mxEdgeStyle routers ====
# -- V8's Math.sin / cos / tan / atan2: fdlibm 5.3 as V8 compiles it for arm64, where the compiler fuses
#    a * b + c into one rounding (a fused multiply-add). Python's math module rounds the last bit differently,
#    and a connector end that lands exactly on a corner or a bounds edge then falls on the other side of a
#    comparison: draw.io shows what V8 computes. Checked bit for bit against node (tools/route_compare.py
#    --libm); arguments beyond 2**19 * pi / 2 (never a rotation) use the math module. --
try:
    _fma = math.fma                                          # Python 3.13+
except AttributeError:
    from fractions import Fraction as _Fr

    def _fma(a, b, c):
        """a * b + c with one rounding."""
        if not (math.isfinite(a) and math.isfinite(b) and math.isfinite(c)):
            return a * b + c
        return float(_Fr(a) * _Fr(b) + _Fr(c))


def _v8_words(x):
    b = struct.unpack(">q", struct.pack(">d", x))[0]
    return b >> 32, b & 0xFFFFFFFF            # signed high word, low word


def _v8_from(hi, lo):
    return struct.unpack(">d", struct.pack(">Q", ((hi & 0xFFFFFFFF) << 32) | (lo & 0xFFFFFFFF)))[0]


_V8_PIO4, _V8_PIO4LO = 7.85398163397448278999e-01, 3.06161699786838301793e-17
_V8_T = (3.33333333333334091986e-01, 1.33333333333201242699e-01, 5.39682539762260521377e-02,
         2.18694882948595424599e-02, 8.86323982359930005737e-03, 3.59207910759131235356e-03,
         1.45620945432529025516e-03, 5.88041240820264096874e-04, 2.46463134818469906812e-04,
         7.81794442939557092300e-05, 7.14072491382608190305e-05, -1.85586374855275456654e-05,
         2.59073051863633712884e-05)
_V8_S = (-1.66666666666666324348e-01, 8.33333333332248946124e-03, -1.98412698298579493134e-04,
         2.75573137070700676789e-06, -2.50507602534068634195e-08, 1.58969099521155010221e-10)
_V8_C = (4.16666666666666019037e-02, -1.38888888888741095749e-03, 2.48015872894767294178e-05,
         -2.75573143513906633035e-07, 2.08757232129817482790e-09, -1.13596475577881948265e-11)
_V8_ATANHI = (4.63647609000806093515e-01, 7.85398163397448278999e-01, 9.82793723247329054082e-01,
              1.57079632679489655800e+00)
_V8_ATANLO = (2.26987774529616870924e-17, 3.06161699786838301793e-17, 1.39033110312309984516e-17,
              6.12323399573676603587e-17)
_V8_AT = (3.33333333333329318027e-01, -1.99999999998764832476e-01, 1.42857142725034663711e-01,
          -1.11111104054623557880e-01, 9.09088713343650656196e-02, -7.69187620504482999495e-02,
          6.66107313738753120669e-02, -5.83357013379057348645e-02, 4.97687799461593236017e-02,
          -3.65315727442169155270e-02, 1.62858201153657823623e-02)
_V8_NPIO2_HW = (0x3FF921FB, 0x400921FB, 0x4012D97C, 0x401921FB, 0x401F6A7A, 0x4022D97C, 0x4025FDBB, 0x402921FB,
                0x402C463A, 0x402F6A7A, 0x4031475C, 0x4032D97C, 0x40346B9C, 0x4035FDBB, 0x40378FDB, 0x403921FB,
                0x403AB41B, 0x403C463A, 0x403DD85A, 0x403F6A7A, 0x40407E4C, 0x4041475C, 0x4042106C, 0x4042D97C,
                0x4043A28C, 0x40446B9C, 0x404534AC, 0x4045FDBB, 0x4046C6CB, 0x40478FDB, 0x404858EB, 0x404921FB)
_V8_PIO2_1, _V8_PIO2_1T = 1.57079632673412561417e+00, 6.07710050650619224932e-11
_V8_PIO2_2, _V8_PIO2_2T = 6.07710050630396597660e-11, 2.02226624879595063154e-21
_V8_PIO2_3, _V8_PIO2_3T = 2.02226624871116645580e-21, 8.47842766036889956997e-32
_V8_INVPIO2 = 6.36619772367581382433e-01


def _v8_rem_pio2(x):
    """(n, y0, y1) with x = n * pi/2 + y0 + y1, |y0| <= pi/4 (fdlibm __ieee754_rem_pio2, medium sizes)."""
    hx, _ = _v8_words(x)
    ix = hx & 0x7FFFFFFF
    if ix <= 0x3FE921FB:
        return 0, x, 0.0
    if ix < 0x4002D97C:
        if hx > 0:
            z = x - _V8_PIO2_1
            if ix != 0x3FF921FB:
                y0 = z - _V8_PIO2_1T
                return 1, y0, (z - y0) - _V8_PIO2_1T
            z -= _V8_PIO2_2
            y0 = z - _V8_PIO2_2T
            return 1, y0, (z - y0) - _V8_PIO2_2T
        z = x + _V8_PIO2_1
        if ix != 0x3FF921FB:
            y0 = z + _V8_PIO2_1T
            return -1, y0, (z - y0) + _V8_PIO2_1T
        z += _V8_PIO2_2
        y0 = z + _V8_PIO2_2T
        return -1, y0, (z - y0) + _V8_PIO2_2T
    if ix > 0x413921FB:
        raise OverflowError("argument too large")
    t = abs(x)
    n = int(_fma(t, _V8_INVPIO2, 0.5))
    fn = float(n)
    r = _fma(-fn, _V8_PIO2_1, t)
    w = fn * _V8_PIO2_1T
    if n < 32 and ix != _V8_NPIO2_HW[n - 1]:
        y0 = r - w
    else:
        j = ix >> 20
        y0 = r - w
        i = j - ((_v8_words(y0)[0] >> 20) & 0x7FF)
        if i > 16:
            t = r
            w = fn * _V8_PIO2_2
            r = t - w
            w = _fma(fn, _V8_PIO2_2T, -((t - r) - w))
            y0 = r - w
            i = j - ((_v8_words(y0)[0] >> 20) & 0x7FF)
            if i > 49:
                t = r
                w = fn * _V8_PIO2_3
                r = t - w
                w = _fma(fn, _V8_PIO2_3T, -((t - r) - w))
                y0 = r - w
    y1 = (r - y0) - w
    if hx < 0:
        return -n, -y0, -y1
    return n, y0, y1


def _v8_ksin(x, y, iy):
    ix = _v8_words(x)[0] & 0x7FFFFFFF
    if ix < 0x3E400000 and int(x) == 0:
        return x
    z = x * x
    v = z * x
    s = _V8_S
    r = _fma(z, _fma(z, _fma(z, _fma(z, s[5], s[4]), s[3]), s[2]), s[1])
    if iy == 0:
        return _fma(v, _fma(z, r, s[0]), x)
    return x - _fma(-v, s[0], _fma(z, 0.5 * y - v * r, -y))


def _v8_kcos(x, y):
    ix = _v8_words(x)[0] & 0x7FFFFFFF
    if ix < 0x3E400000 and int(x) == 0:
        return 1.0
    c = _V8_C
    z = x * x
    r = z * _fma(z, _fma(z, _fma(z, _fma(z, _fma(z, c[5], c[4]), c[3]), c[2]), c[1]), c[0])
    q = _fma(z, r, -(x * y))
    if ix < 0x3FD33333:
        return 1.0 - (0.5 * z - q)
    qx = 0.28125 if ix > 0x3FE90000 else _v8_from(ix - 0x00200000, 0)
    hz = 0.5 * z - qx
    return (1.0 - qx) - (hz - q)


def _v8_ktan(x, y, iy):
    hx, lo = _v8_words(x)
    ix = hx & 0x7FFFFFFF
    if ix < 0x3E300000 and int(x) == 0:
        if ((ix | lo) | (iy + 1)) == 0:
            return 1.0 / abs(x)
        return x if iy == 1 else -1.0 / x
    big = ix >= 0x3FE59428
    if big:
        if hx < 0:
            x, y = -x, -y
        z = _V8_PIO4 - x
        w = _V8_PIO4LO - y
        x, y = z + w, 0.0
    t = _V8_T
    z = x * x
    w = z * z
    r = _fma(w, _fma(w, _fma(w, _fma(w, _fma(w, t[11], t[9]), t[7]), t[5]), t[3]), t[1])
    v = z * _fma(w, _fma(w, _fma(w, _fma(w, _fma(w, t[12], t[10]), t[8]), t[6]), t[4]), t[2])
    s = z * x
    r = _fma(z, _fma(s, r + v, y), y)
    r = _fma(t[0], s, r)
    w = x + r
    if big:
        v = float(iy)
        return float(1 - ((hx >> 30) & 2)) * (v - 2.0 * (x - (w * w / (w + v) - r)))
    if iy == 1:
        return w
    z = _v8_from(_v8_words(w)[0], 0)
    v = r - (z - x)
    a = -1.0 / w
    t0 = _v8_from(_v8_words(a)[0], 0)
    s = _fma(t0, z, 1.0)
    return _fma(a, _fma(t0, v, s), t0)


def _v8_sin(x):
    ix = _v8_words(x)[0] & 0x7FFFFFFF
    if ix <= 0x3FE921FB:
        return _v8_ksin(x, 0.0, 0)
    if ix >= 0x7FF00000:
        return float("nan")
    try:
        n, y0, y1 = _v8_rem_pio2(x)
    except OverflowError:
        return math.sin(x)
    return (_v8_ksin(y0, y1, 1), _v8_kcos(y0, y1), -_v8_ksin(y0, y1, 1), -_v8_kcos(y0, y1))[n & 3]


def _v8_cos(x):
    ix = _v8_words(x)[0] & 0x7FFFFFFF
    if ix <= 0x3FE921FB:
        return _v8_kcos(x, 0.0)
    if ix >= 0x7FF00000:
        return float("nan")
    try:
        n, y0, y1 = _v8_rem_pio2(x)
    except OverflowError:
        return math.cos(x)
    return (_v8_kcos(y0, y1), -_v8_ksin(y0, y1, 1), -_v8_kcos(y0, y1), _v8_ksin(y0, y1, 1))[n & 3]


def _v8_tan(x):
    ix = _v8_words(x)[0] & 0x7FFFFFFF
    if ix <= 0x3FE921FB:
        return _v8_ktan(x, 0.0, 1)
    if ix >= 0x7FF00000:
        return float("nan")
    try:
        n, y0, y1 = _v8_rem_pio2(x)
    except OverflowError:
        return math.tan(x)
    return _v8_ktan(y0, y1, 1 - ((n & 1) << 1))


def _v8_atan(x):
    hx, _ = _v8_words(x)
    ix = hx & 0x7FFFFFFF
    if ix >= 0x44100000:
        if x != x:
            return x
        return _V8_ATANHI[3] + _V8_ATANLO[3] if hx > 0 else -_V8_ATANHI[3] - _V8_ATANLO[3]
    if ix < 0x3FDC0000:
        if ix < 0x3E200000 and 1e300 + x > 1.0:
            return x
        i = -1
    else:
        x = abs(x)
        if ix < 0x3FF30000:
            if ix < 0x3FE60000:
                i, x = 0, (2.0 * x - 1.0) / (2.0 + x)
            else:
                i, x = 1, (x - 1.0) / (x + 1.0)
        elif ix < 0x40038000:
            i, x = 2, (x - 1.5) / _fma(1.5, x, 1.0)
        else:
            i, x = 3, -1.0 / x
    a = _V8_AT
    z = x * x
    w = z * z
    s1 = z * _fma(w, _fma(w, _fma(w, _fma(w, _fma(w, a[10], a[8]), a[6]), a[4]), a[2]), a[0])
    s2 = w * _fma(w, _fma(w, _fma(w, _fma(w, a[9], a[7]), a[5]), a[3]), a[1])
    if i < 0:
        return _fma(-x, s1 + s2, x)
    z = _V8_ATANHI[i] - (_fma(x, s1 + s2, -_V8_ATANLO[i]) - x)
    return -z if hx < 0 else z


def _v8_atan2(y, x):
    pi_o_2, pi, pi_lo = 1.5707963267948965580e+00, 3.1415926535897931160e+00, 1.2246467991473531772e-16
    if x != x or y != y:
        return x + y
    hx, lx = _v8_words(x)
    hy, ly = _v8_words(y)
    ix, iy = hx & 0x7FFFFFFF, hy & 0x7FFFFFFF
    if ((hx - 0x3FF00000) | lx) == 0:
        return _v8_atan(y)
    m = ((hy >> 31) & 1) | ((hx >> 30) & 2)
    if (iy | ly) == 0:
        return y if m < 2 else (pi if m == 2 else -pi)
    if (ix | lx) == 0:
        return -pi_o_2 if hy < 0 else pi_o_2
    if ix == 0x7FF00000 or iy == 0x7FF00000:
        return math.atan2(y, x)
    k = (iy - ix) >> 20
    if k > 60:
        z = pi_o_2 + 0.5 * pi_lo
        m &= 1                       # |y / x| > 2**60: the quadrant is already in the sign
    elif hx < 0 and k < -60:
        z = 0.0
    else:
        z = _v8_atan(abs(y / x))
    if m == 0:
        return z
    if m == 1:
        return -z
    if m == 2:
        return pi - (z - pi_lo)
    return (z - pi_lo) - pi


def _v8_rad(deg):
    """mxUtils.toRadians: Math.PI * deg / 180."""
    return math.pi * deg / 180


def _jr(v):
    return math.floor(v + 0.5)            # JavaScript Math.round


def _unscale(v):
    """mxUtils.unscale at scale 1, translate 0: a six-decimal quantisation (Math.round(1e6 * v) / 1e6)."""
    return _jr(1e6 * v) / 1e6


def _r1(v):
    """Math.round(10 * mxUtils.unscale(v)) / 10, how mxEdgeStyle scales points and boxes."""
    return _jr(10 * _unscale(v)) / 10.0


# -- JavaScript value semantics for style values (mxStylesheet.getCellStyle keeps a number when the text
#    is numeric and the string otherwise; "none" deletes the key) --
_JS_NUM = re.compile(r"^[ \t\r\n]*[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?[ \t\r\n]*$")
_JS_PREFIX = re.compile(r"^[ \t\r\n]*[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")


def _js_val(st, key):
    """The style value as draw.io stores it: None (absent), a float (numeric text) or the string."""
    v = st.get(key)
    if v is None or v == "none":
        return None
    if _JS_NUM.match(v) and "0x" not in v.lower():
        return float(v)
    return v


def _js_true(v):
    """JavaScript truthiness of a stored style value."""
    if v is None:
        return False
    if isinstance(v, float):
        return v != 0 and v == v
    return len(v) > 0


def _js_pf(v):
    """parseFloat of a stored style value (nan when it is not a number)."""
    if v is None:
        return float("nan")
    if isinstance(v, float):
        return v
    m = _JS_PREFIX.match(v)
    return float(m.group(0)) if m else float("nan")


def _js_pf0(st, key):
    """parseFloat(style[key] || 0): spacing and offsets."""
    v = _js_val(st, key)
    return _js_pf(v) if _js_true(v) else 0.0


def _js_pf_or0(st, key):
    """parseFloat(style[key]) || 0: routingCenterX and routingCenterY."""
    v = _js_pf(_js_val(st, key))
    return v if v == v else 0.0


def _js_is1(st, key, default):
    """1 == mxUtils.getValue(style, key, default)."""
    v = _js_val(st, key)
    v = float(default) if v is None else v
    return isinstance(v, float) and v == 1


class _RS:
    """A cell state as the routers see it: a box and a style."""

    def __init__(self, x, y, w, h, style=None):
        self.x, self.y, self.w, self.h, self.style = x, y, w, h, style or {}

    def copy(self):
        return _RS(self.x, self.y, self.w, self.h, self.style)

    def cx(self):
        return self.x + self.w / 2.0

    def cy(self):
        return self.y + self.h / 2.0

    def rcx(self):
        """mxGraphView.getRoutingCenterX: the centre plus routingCenterX of the width."""
        return self.cx() + _js_pf_or0(self.style, "routingCenterX") * self.w

    def rcy(self):
        return self.cy() + _js_pf_or0(self.style, "routingCenterY") * self.h


def _rt_contains(s, x, y):
    return s.x <= x <= s.x + s.w and s.y <= y <= s.y + s.h


def _rt_rot_pt(p, c, cos, sin):
    dx, dy = p[0] - c[0], p[1] - c[1]
    return (dx * cos - dy * sin + c[0], dy * cos + dx * sin + c[1])


def _rt_bbox(x, y, w, h, deg):
    a = _v8_rad(deg)
    cs, sn = _v8_cos(a), _v8_sin(a)
    c = (x + w / 2.0, y + h / 2.0)
    ps = [_rt_rot_pt(p, c, cs, sn) for p in ((x, y), (x + w, y), (x + w, y + h), (x, y + h))]
    # mxRectangle.add, one corner after the other: the width is re-derived from x + width each time
    rx, ry, rw, rh = ps[0][0], ps[0][1], 0.0, 0.0
    for px, py in ps[1:]:
        mnx, mny = min(rx, px), min(ry, py)
        mxx, mxy = max(rx + rw, px), max(ry + rh, py)
        rx, ry, rw, rh = mnx, mny, mxx - mnx, mxy - mny
    return rx, ry, rw, rh


def _rt_intersection(a, b, c, d, e, f, g, h):
    k = (h - f) * (c - a) - (g - e) * (d - b)
    if k == 0:
        return None
    u = ((g - e) * (b - f) - (h - f) * (a - e)) / k
    v = ((c - a) * (b - f) - (d - b) * (a - e)) / k
    if -1e-6 <= u <= 1.000001 and -1e-6 <= v <= 1.000001:
        return (a + u * (c - a), b + u * (d - b))
    return None


# -- perimeters (bounds = (x, y, w, h); point = the next point of the route) --
def _rt_perim_rect(bd, pt, orth):
    x, y, w, h = bd
    cx, cy = x + w / 2.0, y + h / 2.0
    f = _v8_atan2(pt[1] - cy, pt[0] - cx)
    px = py = 0.0
    pi = math.pi
    k = pi / 2 - f
    l = _v8_atan2(h, w)
    if f < -pi + l or f > pi - l:
        px, py = x, cy - w * _v8_tan(f) / 2
    elif f < -l:
        py, px = y, cx - h * _v8_tan(k) / 2
    elif f < l:
        px, py = x + w, cy + w * _v8_tan(f) / 2
    else:
        py, px = y + h, cx + h * _v8_tan(k) / 2
    if orth:
        if x <= pt[0] <= x + w:
            px = pt[0]
        elif y <= pt[1] <= y + h:
            py = pt[1]
        if pt[0] < x:
            px = x
        elif pt[0] > x + w:
            px = x + w
        if pt[1] < y:
            py = y
        elif pt[1] > y + h:
            py = y + h
    return (px, py)


def _rt_perim_ellipse(bd, pt, orth):
    x, y, w, h = bd
    g, hh = w / 2.0, h / 2.0
    k, l = x + g, y + hh
    m, c = pt
    b = int(_unscale(m - k))          # parseInt(mxUtils.unscale(...))
    n = int(_unscale(c - l))
    if b == 0 and n != 0:
        return (k, l + hh * n / abs(n))
    if b == 0 and n == 0:
        return (m, c)
    if orth:
        if y <= c <= y + h:
            a = c - l
            a = math.sqrt(max(g * g * (1 - a * a / (hh * hh)), 0)) if hh else 0
            if m <= x:
                a = -a
            return (k + a, c)
        if x <= m <= x + w:
            a = m - k
            a = math.sqrt(max(hh * hh * (1 - a * a / (g * g)), 0)) if g else 0
            if c <= y:
                a = -a
            return (m, l + a)
    e = g * hh / math.sqrt(hh * hh * b * b + g * g * n * n)
    return (k + e * b, l + e * n)


def _rt_perim_rhombus(bd, pt, orth):
    x, y, w, h = bd
    g, hh = x + w / 2.0, y + h / 2.0
    k, c = pt
    if g == k:
        return (g, y) if hh > c else (g, y + h)
    if hh == c:
        return (x, hh) if g > k else (x + w, hh)
    l, m = g, hh
    if orth:
        if x <= k <= x + w:
            l = k
        elif y <= c <= y + h:
            m = c
    if k < g:
        r = _rt_intersection(k, c, l, m, g, y, x, hh) if c < hh else _rt_intersection(k, c, l, m, g, y + h, x, hh)
    else:
        r = _rt_intersection(k, c, l, m, g, y, x + w, hh) if c < hh else _rt_intersection(k, c, l, m, g, y + h, x + w, hh)
    return r


def _rt_perim_center(bd, pt, orth):
    return (bd[0] + bd[2] / 2.0, bd[1] + bd[3] / 2.0)


def _rt_perim_triangle(bd, pt, orth, style):
    """mxPerimeter.TrianglePerimeter."""
    d = style.get("direction")
    vert = d in ("north", "south")
    f, g, h, k = bd
    a = f + h / 2.0
    l = g + k / 2.0
    m, n, p = (f, g), (f + h, l), (f, g + k)
    if d == "north":
        m, n, p = p, (a, g), (f + h, g + k)
    elif d == "south":
        n, p = (a, g + k), (f + h, g)
    elif d == "west":
        m, n, p = (f + h, g), (f, l), (f + h, g + k)
    cx, cy = pt
    q = math.atan2(cx - a, cy - l) if vert else math.atan2(cy - l, cx - a)
    r = math.atan2(h, k) if vert else math.atan2(k, h)
    inside = (-r < q < r) if d in ("north", "west") else (q < -math.pi + r or q > math.pi - r)
    if inside:
        if orth and ((vert and m[0] <= cx <= p[0]) or (not vert and m[1] <= cy <= p[1])):
            return (cx, m[1]) if vert else (m[0], cy)
        if d == "north":
            return (f + h / 2.0 + k * math.tan(q) / 2.0, g + k)
        if d == "south":
            return (f + h / 2.0 - k * math.tan(q) / 2.0, g)
        if d == "west":
            return (f + h, g + k / 2.0 + h * math.tan(q) / 2.0)
        return (f, g + k / 2.0 - h * math.tan(q) / 2.0)
    if orth:
        dx, dy = a, l
        if g <= cy <= g + k:
            dx = a if vert else (f + h if d == "west" else f)
            dy = cy
        elif f <= cx <= f + h:
            dx = cx
            dy = (g + k if d == "north" else g) if vert else l
        a, l = dx, dy
    if (vert and cx <= f + h / 2.0) or (not vert and cy <= g + k / 2.0):
        r2 = _rt_intersection(cx, cy, a, l, m[0], m[1], n[0], n[1])
    else:
        r2 = _rt_intersection(cx, cy, a, l, n[0], n[1], p[0], p[1])
    return r2 if r2 is not None else (a, l)


def _rt_perim_hexagon(bd, pt, orth, style):
    """mxPerimeter.HexagonPerimeter (getHexagonPerimeterPoint), floors and all."""
    e, f, g, h = bd
    k, a = e + g / 2.0, f + h / 2.0
    l, m = pt
    fl = math.floor
    n = -math.atan2(m - a, l - k)
    pi_, q = math.pi, math.pi / 2.0
    vert = style.get("direction") in ("north", "south")
    b = t = (0.0, 0.0)
    if (l < e and m < f) or (l < e and m > f + h) or (l > e + g and m < f) or (l > e + g and m > f + h):
        orth = False
    if orth:
        if vert:
            if l == k:
                if m <= f:
                    return (k, f)
                if m >= f + h:
                    return (k, f + h)
            elif l < e:
                if m == f + h / 4:
                    return (e, f + h / 4)
                if m == f + 3 * h / 4:
                    return (e, f + 3 * h / 4)
            elif l > e + g:
                if m == f + h / 4:
                    return (e + g, f + h / 4)
                if m == f + 3 * h / 4:
                    return (e + g, f + 3 * h / 4)
            elif l == e:
                if m < a:
                    return (e, f + h / 4)
                if m > a:
                    return (e, f + 3 * h / 4)
            elif l == e + g:
                if m < a:
                    return (e + g, f + h / 4)
                if m > a:
                    return (e + g, f + 3 * h / 4)
            if m == f:
                return (k, f)
            if m == f + h:
                return (k, f + h)
            if l < k:
                if f + h / 4 < m < f + 3 * h / 4:
                    b, t = (e, f), (e, f + h)
                elif m < f + h / 4:
                    b, t = (e - fl(.5 * g), f + fl(.5 * h)), (e + g, f - fl(.25 * h))
                elif m > f + 3 * h / 4:
                    b, t = (e - fl(.5 * g), f + fl(.5 * h)), (e + g, f + fl(1.25 * h))
            elif l > k:
                if f + h / 4 < m < f + 3 * h / 4:
                    b, t = (e + g, f), (e + g, f + h)
                elif m < f + h / 4:
                    b, t = (e, f - fl(.25 * h)), (e + fl(1.5 * g), f + fl(.5 * h))
                elif m > f + 3 * h / 4:
                    b, t = (e + fl(1.5 * g), f + fl(.5 * h)), (e, f + fl(1.25 * h))
        else:
            if m == a:
                if l <= e:
                    return (e, f + h / 2)
                if l >= e + g:
                    return (e + g, f + h / 2)
            elif m < f:
                if l == e + g / 4:
                    return (e + g / 4, f)
                if l == e + 3 * g / 4:
                    return (e + 3 * g / 4, f)
            elif m > f + h:
                if l == e + g / 4:
                    return (e + g / 4, f + h)
                if l == e + 3 * g / 4:
                    return (e + 3 * g / 4, f + h)
            elif m == f:
                if l < k:
                    return (e + g / 4, f)
                if l > k:
                    return (e + 3 * g / 4, f)
            elif m == f + h:
                if l < k:
                    return (e + g / 4, f + h)
                if m > a:                      # (sic: draw.io tests m, not l)
                    return (e + 3 * g / 4, f + h)
            if l == e:
                return (e, a)
            if l == e + g:
                return (e + g, a)
            if m < a:
                if e + g / 4 < l < e + 3 * g / 4:
                    b, t = (e, f), (e + g, f)
                elif l < e + g / 4:
                    b, t = (e - fl(.25 * g), f + h), (e + fl(.5 * g), f - fl(.5 * h))
                elif l > e + 3 * g / 4:
                    b, t = (e + fl(.5 * g), f - fl(.5 * h)), (e + fl(1.25 * g), f + h)
            elif m > a:
                if e + g / 4 < l < e + 3 * g / 4:
                    b, t = (e, f + h), (e + g, f + h)
                elif l < e + g / 4:
                    b, t = (e - fl(.25 * g), f), (e + fl(.5 * g), f + fl(1.5 * h))
                elif l > e + 3 * g / 4:
                    b, t = (e + fl(.5 * g), f + fl(1.5 * h)), (e + fl(1.25 * g), f)
        dx, dy = k, a
        if e <= l <= e + g:
            dx, dy = l, (f + h if m < a else f)
        elif f <= m <= f + h:
            dy, dx = m, (e + g if l < k else e)
        r2 = _rt_intersection(dx, dy, pt[0], pt[1], b[0], b[1], t[0], t[1])
    else:
        if vert:
            ang = math.atan2(h / 4, g / 2)
            if n == ang:
                return (e + g, f + fl(.25 * h))
            if n == q:
                return (e + fl(.5 * g), f)
            if n == pi_ - ang:
                return (e, f + fl(.25 * h))
            if n == -ang:
                return (e + g, f + fl(.75 * h))
            if n == -q:
                return (e + fl(.5 * g), f + h)
            if n == -pi_ + ang:
                return (e, f + fl(.75 * h))
            if -ang < n < ang:
                b, t = (e + g, f), (e + g, f + h)
            elif ang < n < q:
                b, t = (e, f - fl(.25 * h)), (e + fl(1.5 * g), f + fl(.5 * h))
            elif q < n < pi_ - ang:
                b, t = (e - fl(.5 * g), f + fl(.5 * h)), (e + g, f - fl(.25 * h))
            elif (pi_ - ang < n <= pi_) or (-pi_ <= n < -pi_ + ang):
                b, t = (e, f), (e, f + h)
            elif -q < n < -ang:
                b, t = (e + fl(1.5 * g), f + fl(.5 * h)), (e, f + fl(1.25 * h))
            elif -pi_ + ang < n < -q:
                b, t = (e - fl(.5 * g), f + fl(.5 * h)), (e + g, f + fl(1.25 * h))
        else:
            ang = math.atan2(h / 2, g / 4)
            if n == ang:
                return (e + fl(.75 * g), f)
            if n == pi_ - ang:
                return (e + fl(.25 * g), f)
            if n == pi_ or n == -pi_:
                return (e, f + fl(.5 * h))
            if n == 0:
                return (e + g, f + fl(.5 * h))
            if n == -ang:
                return (e + fl(.75 * g), f + h)
            if n == -pi_ + ang:
                return (e + fl(.25 * g), f + h)
            if 0 < n < ang:
                b, t = (e + fl(.5 * g), f - fl(.5 * h)), (e + fl(1.25 * g), f + h)
            elif ang < n < pi_ - ang:
                b, t = (e, f), (e + g, f)
            elif pi_ - ang < n < pi_:
                b, t = (e - fl(.25 * g), f + h), (e + fl(.5 * g), f - fl(.5 * h))
            elif -ang < n < 0:
                b, t = (e + fl(.5 * g), f + fl(1.5 * h)), (e + fl(1.25 * g), f)
            elif -pi_ + ang < n < -ang:
                b, t = (e, f + h), (e + g, f + h)
            elif -pi_ < n < -pi_ + ang:
                b, t = (e - fl(.25 * g), f), (e + fl(.5 * g), f + fl(1.5 * h))
        r2 = _rt_intersection(k, a, pt[0], pt[1], b[0], b[1], t[0], t[1])
    return r2 if r2 is not None else (k, a)


def _rt_polygon_point(poly, b, c):
    """mxUtils.getPerimeterPoint: where the segment b-c crosses the polygon, nearest to c."""
    best = None
    for i in range(len(poly) - 1):
        r = _rt_intersection(poly[i][0], poly[i][1], poly[i + 1][0], poly[i + 1][1], b[0], b[1], c[0], c[1])
        if r is not None:
            d = (c[0] - r[0]) ** 2 + (c[1] - r[1]) ** 2
            if best is None or best[1] > d:
                best = (r, d)
    return best[0] if best else None


def _rt_perim_hexagon2(bd, pt, orth, style):
    """draw.io's HexagonPerimeter2 (size / fixedSize hexagon) through its polygon perimeter helper."""
    fixed = str(style.get("fixedSize", "0")) != "0"
    size = _f(style.get("size"), 20.0 if fixed else 0.25) if style.get("size") is not None \
        else (20.0 if fixed else 0.25)
    x, y, w, h = bd
    cx, cy = x + w / 2.0, y + h / 2.0
    if style.get("direction") in ("north", "south"):
        ry = max(0.0, min(h, size)) if fixed else h * max(0.0, min(1.0, size))
        poly = [(cx, y), (x + w, y + ry), (x + w, y + h - ry), (cx, y + h), (x, y + h - ry), (x, y + ry), (cx, y)]
    else:
        rx = max(0.0, min(w, size)) if fixed else w * max(0.0, min(1.0, size))
        poly = [(x + rx, y), (x + w - rx, y), (x + w, cy), (x + w - rx, y + h), (x + rx, y + h), (x, cy), (x + rx, y)]
    J = None
    if orth:
        v = [cx, cy]
        if pt[0] < x or pt[0] > x + w:
            v[1] = pt[1]
            J = _rt_polygon_point(poly, v, pt)
            if J is None:
                v[0] = x - 1 if pt[0] > v[0] else x + w + 1
                J = _rt_polygon_point(poly, v, pt)
        else:
            v[0] = pt[0]
            J = _rt_polygon_point(poly, v, pt)
            if J is None and (pt[1] < y or pt[1] > y + h):
                v[1] = y - 1 if pt[1] > v[1] else y + h + 1
                J = _rt_polygon_point(poly, v, pt)
    return J if J is not None else _rt_polygon_point(poly, (cx, cy), pt)


_RT_PERIMETERS = {"rectanglePerimeter": _rt_perim_rect, "ellipsePerimeter": _rt_perim_ellipse,
                  "rhombusPerimeter": _rt_perim_rhombus, "centerPerimeter": _rt_perim_center,
                  "trianglePerimeter": _rt_perim_triangle, "hexagonPerimeter": _rt_perim_hexagon,
                  "hexagonPerimeter2": _rt_perim_hexagon2}
_RT_NEEDS_STYLE = (_rt_perim_triangle, _rt_perim_hexagon, _rt_perim_hexagon2)


_RT_RECT_SHAPES = ("rectangle", "label", "process", "internalStorage")


def _rt_rounded_flags(style):
    return _js_is1(style, "roundedPerimeter", 0) and _js_is1(style, "rounded", 0) \
        and style.get("perimeter") != "outlinePerimeter"


def _rt_is_rounded_perimeter(state):
    """Graph.isRoundedPerimeter: a plain rectangle, label, process or internal-storage shape (no stencil) with
    rounded=1 and roundedPerimeter=1. Anything else the flags might still reach raises, so it never goes silent."""
    st = state.style
    if not _rt_rounded_flags(st):
        return False
    shape = st.get("shape")
    first = st.get("__first", "")
    if shape is None and first and "=" not in first and first not in ("rectangle", "label", "process", "internalStorage"):
        raise NotImplementedError("rounded perimeter on the named style " + first)
    if shape is None:
        return True
    if shape in _RT_RECT_SHAPES:
        return True
    if shape.startswith("mxgraph.") or shape in ("ellipse", "rhombus", "cloud", "hexagon", "triangle", "parallelogram",
                                                  "trapezoid", "step", "cylinder3", "cylinder"):
        if shape in ("rhombus", "hexagon", "triangle", "parallelogram", "trapezoid", "step"):
            raise NotImplementedError("rounded polygon perimeter")
        return False
    raise NotImplementedError("rounded perimeter on shape " + shape)


def _rt_arc_value(style, key, default):
    v = _js_val(style, key)
    if v is None:
        return default
    if not isinstance(v, float):
        raise NotImplementedError("non-numeric " + key)
    return v


def _rt_rounded_radius(state):
    """Graph.getRoundedPerimeterRadius at scale 1."""
    w, h = state.w, state.h
    if _js_is1(state.style, "absoluteArcSize", 0):
        return min(w / 2.0, h / 2.0, _rt_arc_value(state.style, "arcSize", 20.0) / 2.0)
    k = _rt_arc_value(state.style, "arcSize", 15.0) / 100.0
    return min(w * k, h * k, w / 2.0, h / 2.0)


def _rt_rounded_arc(state, bd):
    """Graph.getRoundedPerimeterArcSize: the radius grown with the perimeter bounds (spacing)."""
    z = _rt_rounded_radius(state)
    return max(0.0, z + (bd[2] - state.w) / 2.0) if z > 0 else 0.0


def _rt_rounded_center(bd, r, pt):
    """Graph.getRoundedPerimeterArcCenter: the centre of the corner arc the point lies beyond, or None."""
    z, f, h, k = bd[0] + r, bd[0] + bd[2] - r, bd[1] + r, bd[1] + bd[3] - r
    if r > 0 and (pt[0] < z or pt[0] > f) and (pt[1] < h or pt[1] > k):
        return (z if pt[0] < z else f, h if pt[1] < h else k)
    return None


def _rt_perim_rounded(state):
    """Graph.roundedRectanglePerimeter for `state`: the rectangle perimeter bent round the corner arcs."""
    def fn(bd, u, orth):
        f = _rt_perim_rect(bd, u, orth)
        r = _rt_rounded_arc(state, bd)
        n = _rt_rounded_center(bd, r, f)
        if n is None:
            return f
        hh, yy = f[0] - n[0], f[1] - n[1]
        if orth and bd[0] <= u[0] <= bd[0] + bd[2]:
            return (f[0], n[1] + (-1 if yy < 0 else 1) * math.sqrt(max(0.0, r * r - hh * hh)))
        if orth and bd[1] <= u[1] <= bd[1] + bd[3]:
            return (n[0] + (-1 if hh < 0 else 1) * math.sqrt(max(0.0, r * r - yy * yy)), f[1])
        cx, cy = bd[0] + bd[2] / 2.0, bd[1] + bd[3] / 2.0
        x, y = f[0] - cx, f[1] - cy
        la, na = cx - n[0], cy - n[1]
        ta = x * x + y * y
        qa = la * x + na * y
        t = (-qa + math.sqrt(max(0.0, qa * qa - ta * (la * la + na * na - r * r)))) / ta
        return (cx + x * t, cy + y * t)
    return fn


def _rt_rounded_point(state, pt):
    """Graph.getRoundedPerimeterPoint: a point projected onto the rounded outline of an unrotated-then-rotated box."""
    bd = _rt_perimeter_bounds(state)
    r = _rt_rounded_arc(state, bd)
    if r > 0:
        c = (bd[0] + bd[2] / 2.0, bd[1] + bd[3] / 2.0)
        a = _v8_rad(_sv_num(state.style.get("rotation"), 0.0))
        p = _rt_rot_pt(pt, c, _v8_cos(-a), _v8_sin(-a)) if a != 0 else pt
        p = _rt_perim_rect(bd, p, False)
        n = _rt_rounded_center(bd, r, p)
        if n is not None:
            x, y = p[0] - n[0], p[1] - n[1]
            d = math.sqrt(x * x + y * y)
            q = (n[0] + x * r / d, n[1] + y * r / d)
            return _rt_rot_pt(q, c, _v8_cos(a), _v8_sin(a)) if a != 0 else q
    return pt


def _rt_perim_fn(style):
    per = style.get("perimeter")
    first = style.get("__first", "")
    if per is None:
        per = {"ellipse": "ellipsePerimeter", "rhombus": "rhombusPerimeter",
               "triangle": "trianglePerimeter"}.get(first, "rectanglePerimeter")
    if per not in _RT_PERIMETERS:
        raise NotImplementedError("perimeter " + str(per))
    fn = _RT_PERIMETERS[per]
    if fn in _RT_NEEDS_STYLE:
        return lambda bd, pt, orth: fn(bd, pt, orth, style)
    return fn


def _rt_perimeter_bounds(state, spacing=0.0):
    """mxGraphView.getPerimeterBounds: the box grown by the given spacing and the terminal's own perimeterSpacing."""
    sp = spacing + _js_pf0(state.style, "perimeterSpacing")
    x, y, w, h = state.x, state.y, state.w, state.h
    if sp != 0:
        x, y, w, h = x - sp, y - sp, w + 2 * sp, h + 2 * sp
    return x, y, w, h


def _rt_perimeter_point(state, pt, orth, spacing=0.0):
    """mxGraphView.getPerimeterPoint: `spacing` is the edge's own perimeter spacing; the terminal's is added
    by getPerimeterBounds. A flipped terminal is met through the mirrored point."""
    bd = _rt_perimeter_bounds(state, spacing)
    if not (bd[2] > 0 or bd[3] > 0):
        return (state.cx(), state.cy())
    fn = _rt_perim_fn(state.style)
    if fn is _rt_perim_rect and _rt_is_rounded_perimeter(state):
        fn = _rt_perim_rounded(state)
    elif fn is _rt_perim_rhombus and _rt_rounded_flags(state.style):
        raise NotImplementedError("rounded polygon perimeter")
    fh, fv = _js_is1(state.style, "flipH", 0), _js_is1(state.style, "flipV", 0)
    bcx, bcy = bd[0] + bd[2] / 2.0, bd[1] + bd[3] / 2.0
    e = (2 * bcx - pt[0] if fh else pt[0], 2 * bcy - pt[1] if fv else pt[1])
    r = fn(bd, e, orth)
    if r is None:
        return (state.cx(), state.cy())
    return (2 * bcx - r[0] if fh else r[0], 2 * bcy - r[1] if fv else r[1])


def _rt_connection_point(s, est, pre):
    """Graph.getConnectionPoint at scale 1 and unrounded, for the exit (pre="exit") or entry port of an edge
    whose style is `est`: the normalised point and its offset on the terminal's perimeter bounds, then
    flipH/flipV, direction (anchorPointDirection), the perimeter and the terminal's rotation. With
    legacyAnchorPoints (draw.io's default) it is Graph.getLegacyConnectionPoint, otherwise
    mxGraph.getConnectionPoint."""
    ss = s.style
    pxn, pyn = _js_pf(_js_val(est, pre + "X")), _js_pf(_js_val(est, pre + "Y"))
    if pxn != pxn or pyn != pyn:
        raise ValueError("port")
    dx, dy = _js_pf(_js_val(est, pre + "Dx")), _js_pf(_js_val(est, pre + "Dy"))
    dx, dy = (dx if math.isfinite(dx) else 0.0), (dy if math.isfinite(dy) else 0.0)
    pv = _js_val(est, pre + "Perimeter")
    perim = True if pv is None else _js_true(pv)
    # Graph.getConnectionPoint only projects onto an outline or rounded perimeter when the port asks for the perimeter
    if perim and ss.get("perimeter") == "outlinePerimeter":
        raise NotImplementedError("outline perimeter")
    rounded_port = perim and _rt_is_rounded_perimeter(s)
    bx, by, bw, bh = _rt_perimeter_bounds(s)
    hx, hy = bx + bw / 2.0, by + bh / 2.0
    direction = ss.get("direction")
    vert = direction in ("north", "south")
    legacy = _js_is1(ss, "legacyAnchorPoints", 1)
    apd = direction is not None and _js_is1(ss, "anchorPointDirection", 1)
    n = {"north": 270, "west": 180, "south": 90}.get(direction, 0) if apd else 0
    if vert and (apd or not legacy):
        t = (bw - bh) / 2.0
        bx, by = bx + t, by - t
        bw, bh = bh, bw
    z = (bx + pxn * bw + dx, by + pyn * bh + dy)
    yrot = _js_val(ss, "rotation")
    yrot = yrot if isinstance(yrot, float) else 0.0
    cs = {0: (1.0, 0.0), 90: (0.0, 1.0), 180: (-1.0, 0.0), 270: (0.0, -1.0)}

    def flipped(z):
        fh, fv = _js_is1(ss, "flipH", 0), _js_is1(ss, "flipV", 0)
        if vert:
            fh, fv = fv, fh
        return (2 * (bx + bw / 2.0) - z[0] if fh else z[0], 2 * (by + bh / 2.0) - z[1] if fv else z[1])
    if legacy:
        if perim:
            if n:
                z = _rt_rot_pt(z, (hx, hy), cs[n][0], cs[n][1])
            z = _rt_perimeter_point(s, z, False)
        else:
            yrot += n
            z = flipped(z)
    else:
        z = flipped(z)
        if n:
            z = _rt_rot_pt(z, (hx, hy), cs[n][0], cs[n][1])
        if perim:
            z = _rt_perimeter_point(s, z, False)
    if yrot != 0 and z is not None:
        a = _v8_rad(yrot)
        z = _rt_rot_pt(z, (hx, hy), _v8_cos(a), _v8_sin(a))
    if rounded_port and z is not None:
        z = _rt_rounded_point(s, z)
    return z


def _rt_is_orthogonal(est, fn):
    """mxGraph.isOrthogonal: an explicit orthogonal style (0 included) wins over the router's own default."""
    v = _js_val(est, "orthogonal")
    return _js_true(v) if v is not None else fn is not None


def _rt_floating(state, nxt, orth, estyle, is_source):
    rot = _sv_num(state.style.get("rotation"), 0.0)
    rad = _v8_rad(rot)
    c = (state.cx(), state.cy())
    g = (rot % 90) == 0
    e = nxt
    if rad != 0:
        k, l = _v8_cos(-rad), _v8_sin(-rad)
        if g:
            k, l = _jr(k), _jr(l)
        e = _rt_rot_pt(e, c, k, l)
    sp = _js_pf0(estyle, "perimeterSpacing") + _js_pf0(
        estyle, "sourcePerimeterSpacing" if is_source else "targetPerimeterSpacing")
    a = _rt_perimeter_point(state, e, bool(g and orth), sp)
    if rad != 0:
        k, l = _v8_cos(rad), _v8_sin(rad)
        if g:
            k, l = _jr(k), _jr(l)
        a = _rt_rot_pt(a, c, k, l)
    return a


def _rt_port_constraints(state, estyle, is_source, default):
    v = state.style.get("portConstraint")
    if v is None:
        v = estyle.get("sourcePortConstraint" if is_source else "targetPortConstraint")
    if v is None:
        return default
    d = str(v)
    rot = _sv_num(state.style.get("rotation"), 0.0) if state.style.get("portConstraintRotation") == "1" else 0.0
    a = 0
    if rot > 45:
        a = 1
        if rot >= 135:
            a = 2
    elif rot < -45:
        a = 3
        if rot <= -135:
            a = 2
    b = 0
    table = {"north": (_DM_N, _DM_E, _DM_S, _DM_W), "west": (_DM_W, _DM_N, _DM_E, _DM_S),
             "south": (_DM_S, _DM_W, _DM_N, _DM_E), "east": (_DM_E, _DM_S, _DM_W, _DM_N)}
    for key, masks in table.items():
        if key in d:
            b |= masks[a]
    return b


def _rt_reverse(a):
    return ((a & _DM_W) << 3) | ((a & _DM_N) << 1) | ((a & _DM_S) >> 1) | ((a & _DM_E) >> 3)


def _rt_jetty(estyle, is_source):
    v = estyle.get("sourceJettySize" if is_source else "targetJettySize", estyle.get("jettySize", 10))
    if v == "auto":
        arrow = estyle.get("startArrow" if is_source else "endArrow", "none")
        if arrow != "none":
            size = _sv_num(estyle.get("startSize" if is_source else "endSize"), 6.0)
            return max(2, math.ceil((size + 10) / 10.0)) * 10
        return 20
    return _sv_num(v, 10.0)


def _rt_elbow(estyle, b, c, ctrl, e, abs_pts):
    f = ctrl[0] if ctrl else None
    g = h = False
    if b is not None and c is not None:
        if f is not None:
            k, l = min(b.x, c.x), max(b.x + b.w, c.x + c.w)
            h0, m = min(b.y, c.y), max(b.y + b.h, c.y + c.h)
            g = f[1] < h0 or f[1] > m
            h = f[0] < k or f[0] > l
        else:
            k, l = max(b.x, c.x), min(b.x + b.w, c.x + c.w)
            g = (k == l)
            if not g:
                h = max(b.y, c.y) == min(b.y + b.h, c.y + c.h)
    if h or (not g and estyle.get("elbow") != "vertical"):
        _rt_side_to_side(estyle, b, c, ctrl, e, abs_pts)
    else:
        _rt_top_to_bottom(estyle, b, c, ctrl, e, abs_pts)


def _rt_side_to_side(estyle, b, c, ctrl, e, abs_pts):
    d = ctrl[0] if ctrl else None
    h, g = abs_pts[0], abs_pts[-1]
    if h is not None:
        b = _RS(h[0], h[1], 0, 0)
    if g is not None:
        c = _RS(g[0], g[1], 0, 0)
    if b is None or c is None:
        return
    a = max(b.x, c.x)
    h2 = min(b.x + b.w, c.x + c.w)
    a = d[0] if d is not None else _jr(_unscale(h2 + (a - h2) / 2.0))
    hy, fy = b.rcy(), c.rcy()
    if d is not None:
        if b.y <= d[1] <= b.y + b.h:
            hy = d[1]
        if c.y <= d[1] <= c.y + c.h:
            fy = d[1]
    if not _rt_contains(c, a, hy) and not _rt_contains(b, a, hy):
        e.append((a, hy))
    if not _rt_contains(c, a, fy) and not _rt_contains(b, a, fy):
        e.append((a, fy))
    if len(e) == 1:
        if d is not None:
            if not _rt_contains(c, a, d[1]) and not _rt_contains(b, a, d[1]):
                e.append((a, d[1]))
        else:
            f = max(b.y, c.y)
            e.append((a, f + (min(b.y + b.h, c.y + c.h) - f) / 2.0))


def _rt_top_to_bottom(estyle, b, c, ctrl, e, abs_pts):
    d = ctrl[0] if ctrl else None
    h, g = abs_pts[0], abs_pts[-1]
    if h is not None:
        b = _RS(h[0], h[1], 0, 0)
    if g is not None:
        c = _RS(g[0], g[1], 0, 0)
    if b is None or c is None:
        return
    hy = max(b.y, c.y)
    gy = min(b.y + b.h, c.y + c.h)
    a = b.rcx()
    if d is not None and b.x <= d[0] <= b.x + b.w:
        a = d[0]
    hy = d[1] if d is not None else _jr(_unscale(gy + (hy - gy) / 2.0))
    if not _rt_contains(c, a, hy) and not _rt_contains(b, a, hy):
        e.append((a, hy))
    a = d[0] if d is not None and c.x <= d[0] <= c.x + c.w else c.rcx()
    if not _rt_contains(c, a, hy) and not _rt_contains(b, a, hy):
        e.append((a, hy))
    if len(e) == 1:
        if d is not None:
            if not _rt_contains(c, d[0], hy) and not _rt_contains(b, d[0], hy):
                e.append((d[0], hy))
        else:
            f = max(b.x, c.x)
            e.append((f + (min(b.x + b.w, c.x + c.w) - f) / 2.0, hy))


def _rt_segment(estyle, b, c, ctrl, e, abs_pts):
    h = [None if p is None else (_r1(p[0]), _r1(p[1])) for p in abs_pts]
    k = None if b is None else _RS(_r1(b.x), _r1(b.y), _r1(b.w), _r1(b.h), b.style)
    l = None if c is None else _RS(_r1(c.x), _r1(c.y), _r1(c.w), _r1(c.h), c.style)
    m, n = k, l
    p = []
    q = [_unscale(e[0][0]), _unscale(e[0][1])] if e and e[0] is not None else None
    r = True
    t = h[0]
    if t is None and k is not None:
        t = [k.rcx(), k.rcy()]
    elif t is not None:
        t = [t[0], t[1]]
    v = len(h) - 1
    y = None
    d = None
    if ctrl:
        u = [[_unscale(pt[0]), _unscale(pt[1])] for pt in ctrl]
        if t is not None and u[0] is not None:
            if abs(u[0][0] - t[0]) < 1:
                u[0][0] = t[0]
            if abs(u[0][1] - t[1]) < 1:
                u[0][1] = t[1]
        y = h[v]
        if y is not None and u[-1] is not None:
            if abs(u[-1][0] - y[0]) < 1:
                u[-1][0] = y[0]
            if abs(u[-1][1] - y[1]) < 1:
                u[-1][1] = y[1]
        d = u[0]
        w, A, C, B = k, m, h[0], d
        if C is not None:
            w = None
        for x in range(2):
            z = C is not None and C[0] == B[0]
            H = C is not None and C[1] == B[1]
            E = w is not None and A.y <= B[1] <= A.y + A.h
            Bb = w is not None and A.x <= B[0] <= A.x + A.w
            w2 = H or (C is None and E)
            A2 = z or (C is None and Bb)
            if x != 0 or not ((w2 and A2) or (z and H)):
                if C is not None and not H and not z and (E or Bb):
                    r = not E
                    break
                if A2 or w2:
                    r = w2
                    if x == 1:
                        r = w2 if len(u) % 2 == 0 else A2
                    break
            w, A = l, n
            C = h[v]
            if C is not None:
                w = None
            B = u[-1]
            if z and H:
                u = u[1:]
        if r and ((h[0] is not None and h[0][1] != d[1]) or (h[0] is None and k is not None and (d[1] < m.y or d[1] > m.y + m.h))):
            p.append([t[0], d[1]])
        elif (not r) and ((h[0] is not None and h[0][0] != d[0]) or (h[0] is None and k is not None and (d[0] < m.x or d[0] > m.x + m.w))):
            p.append([d[0], t[1]])
        if r:
            t[1] = d[1]
        else:
            t[0] = d[0]
        for x in range(len(u)):
            r = not r
            d = u[x]
            if r:
                t[1] = d[1]
            else:
                t[0] = d[0]
            p.append([t[0], t[1]])
    else:
        d = t
        r = True
    t = h[v]
    if t is None and l is not None:
        t = (l.rcx(), l.rcy())
    if t is not None and d is not None:
        if r and ((h[v] is not None and h[v][1] != d[1]) or (h[v] is None and l is not None and (d[1] < n.y or d[1] > n.y + n.h))):
            p.append([t[0], d[1]])
        elif (not r) and ((h[v] is not None and h[v][0] != d[0]) or (h[v] is None and l is not None and (d[0] < n.x or d[0] > n.x + n.w))):
            p.append([d[0], t[1]])
    if b is None or b is not c or estyle.get("innerLoopWaypoints", "0") != "1":
        if h[0] is None and k is not None:
            while p and _rt_contains(m, p[0][0], p[0][1]):
                p.pop(0)
        if h[v] is None and l is not None:
            while p and _rt_contains(n, p[-1][0], p[-1][1]):
                p.pop()
    for a in p:
        a[0], a[1] = _jr(10 * a[0]) / 10.0, _jr(10 * a[1]) / 10.0      # Math.round(10 * v) / 10, no unscale
        if q is None or abs(q[0] - a[0]) >= 1 or abs(q[1] - a[1]) >= 1:
            e.append((a[0], a[1]))
            q = a
    if (y is not None and e and e[-1] is not None
            and abs(y[0] - _unscale(e[-1][0])) <= 1 and abs(y[1] - _unscale(e[-1][1])) <= 1):
        e.pop()
        if e and e[-1] is not None:
            last = list(e[-1])
            if abs(_unscale(last[0]) - y[0]) < 1:
                last[0] = y[0]
            if abs(_unscale(last[1]) - y[1]) < 1:
                last[1] = y[1]
            e[-1] = tuple(last)


def _rt_orth(estyle, b, c, ctrl, e, abs_pts):
    f0 = [None if p is None else (_r1(p[0]), _r1(p[1])) for p in abs_pts]
    g = None if b is None else _RS(_r1(b.x), _r1(b.y), _r1(b.w), _r1(b.h), b.style)
    h = None if c is None else _RS(_r1(c.x), _r1(c.y), _r1(c.w), _r1(c.h), c.style)
    k, l = f0[0], f0[-1]
    f = g.x if g is not None else k[0]
    m = g.y if g is not None else k[1]
    n = g.w if g is not None else 1
    p = g.h if g is not None else 1
    q = h.x if h is not None else l[0]
    r = h.y if h is not None else l[1]
    t = h.w if h is not None else 1
    v = h.h if h is not None else 1
    u = _rt_jetty(estyle, True)
    x = _rt_jetty(estyle, False)
    y = x + u
    close = False
    if k is not None and l is not None:
        dx, dy = l[0] - k[0], l[1] - k[1]
        close = dx * dx + dy * dy < y * y
    if close or ctrl:
        _rt_segment(estyle, b, c, ctrl, e, abs_pts)
        return
    cc = [_DM_ALL, _DM_ALL]
    if g is not None:
        cc[0] = _rt_port_constraints(g, estyle, True, _DM_ALL)
        rot = _sv_num(g.style.get("rotation"), 0.0)
        if rot != 0:
            f, m, n, p = _rt_bbox(f, m, n, p, rot)
    if h is not None:
        cc[1] = _rt_port_constraints(h, estyle, False, _DM_ALL)
        rot = _sv_num(h.style.get("rotation"), 0.0)
        if rot != 0:
            q, r, t, v = _rt_bbox(q, r, t, v, rot)
    if not (n != 0 and p != 0 and t != 0 and v != 0):
        return
    bb = [0, 0]
    F = [[f, m, n, p], [q, r, t, v]]
    jet = [u, x]
    limits = [[0] * 9, [0] * 9]
    for w in range(2):
        limits[w][1] = F[w][0] - jet[w]
        limits[w][2] = F[w][1] - jet[w]
        limits[w][4] = F[w][0] + F[w][2] + jet[w]
        limits[w][8] = F[w][1] + F[w][3] + jet[w]
    sy = F[0][1] + F[0][3] / 2.0
    ty = F[1][1] + F[1][3] / 2.0
    dxc = F[0][0] + F[0][2] / 2.0 - (F[1][0] + F[1][2] / 2.0)
    dyc = sy - ty
    quad = 0
    if dxc < 0:
        quad = 2 if dyc < 0 else 1
    elif dyc <= 0:
        quad = 3
        if dxc == 0:
            quad = 2
    mpt = k if g is not None else None
    kk = [[.5, .5], [.5, .5]]
    if g is None:
        kk[0] = [0, 0]
    if h is None:
        kk[1] = [0, 0]
    for w in range(2):
        if mpt is not None:
            kk[w][0] = (mpt[0] - F[w][0]) / F[w][2]
            if abs(mpt[0] - F[w][0]) <= 1:
                bb[w] = _DM_W
            elif abs(mpt[0] - F[w][0] - F[w][2]) <= 1:
                bb[w] = _DM_E
            kk[w][1] = (mpt[1] - F[w][1]) / F[w][3]
            if abs(mpt[1] - F[w][1]) <= 1:
                bb[w] = _DM_N
            elif abs(mpt[1] - F[w][1] - F[w][3]) <= 1:
                bb[w] = _DM_S
        mpt = l if h is not None else None
    w1 = F[0][1] - (F[1][1] + F[1][3])
    l1 = F[0][0] - (F[1][0] + F[1][2])
    m1 = F[1][1] - (F[0][1] + F[0][3])
    n1 = F[1][0] - (F[0][0] + F[0][2])
    sep = {1: max(l1 - y, 0), 2: max(w1 - y, 0), 4: max(m1 - y, 0), 3: max(n1 - y, 0)}
    gg = [_DM_W if l1 >= n1 else _DM_E, 0]
    hh = [_DM_N if w1 >= m1 else _DM_S, 0]
    gg[1] = _rt_reverse(gg[0])
    hh[1] = _rt_reverse(hh[0])
    lmax = l1 if l1 >= n1 else n1
    mmax = w1 if w1 >= m1 else m1
    nn = [[0, 0], [0, 0]]
    done = False
    for w in range(2):
        if bb[w] == 0:
            if (gg[w] & cc[w]) == 0:
                gg[w] = _rt_reverse(gg[w])
            if (hh[w] & cc[w]) == 0:
                hh[w] = _rt_reverse(hh[w])
            nn[w][0] = hh[w]
            nn[w][1] = gg[w]
    if mmax > 0 and lmax > 0:
        if (gg[0] & cc[0]) > 0 and (hh[1] & cc[1]) > 0:
            nn[0][0], nn[0][1], nn[1][0], nn[1][1] = gg[0], hh[0], hh[1], gg[1]
            done = True
        elif (hh[0] & cc[0]) > 0 and (gg[1] & cc[1]) > 0:
            nn[0][0], nn[0][1], nn[1][0], nn[1][1] = hh[0], gg[0], gg[1], hh[1]
            done = True
    if mmax > 0 and not done:
        nn[0][0], nn[0][1], nn[1][0], nn[1][1] = hh[0], gg[0], hh[1], gg[1]
        done = True
    if lmax > 0 and not done:
        nn[0][0], nn[0][1], nn[1][0], nn[1][1] = gg[0], hh[0], gg[1], hh[1]
    yy = [0, 0]
    for w in range(2):
        if bb[w] == 0:
            if (nn[w][0] & cc[w]) == 0:
                nn[w][0] = nn[w][1]
            yy[w] = nn[w][0] & cc[w]
            yy[w] |= (nn[w][1] & cc[w]) << 8
            yy[w] |= (nn[1 - w][w] & cc[w]) << 16
            yy[w] |= (nn[1 - w][1 - w] & cc[w]) << 24
            if (yy[w] & 15) == 0:
                yy[w] <<= 8
            if (yy[w] & 3840) == 0:
                yy[w] = (yy[w] & 15) | (yy[w] >> 8)
            if (yy[w] & 983040) == 0:
                yy[w] = (yy[w] & 65535) | ((yy[w] & 251658240) >> 8)
            bb[w] = yy[w] & 15
            if cc[w] in (_DM_W, _DM_N, _DM_E, _DM_S):
                bb[w] = cc[w]
    c0 = 3 if bb[0] == _DM_E else bb[0]
    y1 = 3 if bb[1] == _DM_E else bb[1]
    c0 -= quad
    y1 -= quad
    if c0 < 1:
        c0 += 4
    if y1 < 1:
        y1 += 4
    pattern = _ORTH_PATTERNS[c0 - 1][y1 - 1]
    wp = [[0.0, 0.0] for _ in range(12)]
    wp[0][0], wp[0][1] = F[0][0], F[0][1]
    if bb[0] == _DM_W:
        wp[0][0] -= u
        wp[0][1] += kk[0][1] * F[0][3]
    elif bb[0] == _DM_S:
        wp[0][0] += kk[0][0] * F[0][2]
        wp[0][1] += F[0][3] + u
    elif bb[0] == _DM_E:
        wp[0][0] += F[0][2] + u
        wp[0][1] += kk[0][1] * F[0][3]
    elif bb[0] == _DM_N:
        wp[0][0] += kk[0][0] * F[0][2]
        wp[0][1] -= u
    ui = 0
    g0 = yv = 0 if (bb[0] & (_DM_E | _DM_W)) > 0 else 1
    for w in range(len(pattern)):
        pw = pattern[w]
        hbits = pw & 15
        pi = 3 if hbits == _DM_E else hbits
        pi += quad
        if pi > 4:
            pi -= 4
        vec = _DIR_VECTORS[pi - 1]
        ho = 0 if pi % 2 > 0 else 1
        if ho != yv:
            ui += 1
            wp[ui][0], wp[ui][1] = wp[ui - 1][0], wp[ui - 1][1]
        is_t = (pw & 2048) > 0
        is_s = (pw & 1024) > 0
        mm = (pw & 480) >> 5
        mm <<= quad
        if mm > 15:
            mm >>= 4
        center = (pw & 512) > 0
        if (is_s or is_t) and mm < 9:
            pi2 = 0 if is_s else 1
            if center and ho == 0:
                mv = F[pi2][0] + kk[pi2][0] * F[pi2][2]
            elif center:
                mv = F[pi2][1] + kk[pi2][1] * F[pi2][3]
            else:
                mv = limits[pi2][mm]
            if ho == 0:
                mv = (mv - wp[ui][0]) * vec[0]
                if mv > 0:
                    wp[ui][0] += vec[0] * mv
            else:
                mv = (mv - wp[ui][1]) * vec[1]
                if mv > 0:
                    wp[ui][1] += vec[1] * mv
        elif center:
            wp[ui][0] += vec[0] * abs(sep[pi] / 2.0)
            wp[ui][1] += vec[1] * abs(sep[pi] / 2.0)
        if ui > 0 and wp[ui][ho] == wp[ui - 1][ho]:
            ui -= 1
        else:
            yv = ho
    last_h = 0 if (bb[1] & (_DM_E | _DM_W)) > 0 else 1
    for w in range(ui + 1):
        if w == ui and not ((0 if last_h == g0 else 1) == (ui + 1) % 2):
            break
        e.append((_jr(10 * wp[w][0]) / 10.0, _jr(10 * wp[w][1]) / 10.0))
    a = 1
    while a < len(e):
        if e[a - 1] is not None and e[a] is not None and e[a - 1][0] == e[a][0] and e[a - 1][1] == e[a][1]:
            e.pop(a)
        else:
            a += 1


def _rt_entity_relation(estyle, b, c, ctrl, e, abs_pts):
    """mxEdgeStyle.EntityRelation: leave each end sideways by `segment` (30), join them with a diagonal
    (or a bracket when both ends face the same side)."""
    seg = _f(estyle.get("segment"), 30.0)
    k, l = abs_pts[0], abs_pts[-1]
    lt = lambda q, r: q < r
    m = False
    if b is not None:
        rx = getattr(b, "relx", None)
        if rx is not None:
            m = 0.5 >= rx
        elif c is not None:
            m = lt(l[0] if l is not None else c.x + c.w, k[0] if k is not None else b.x)
    if k is not None:
        b = _RS(k[0], k[1], 0, 0)
    elif b is not None:
        p = _rt_port_constraints(b, estyle, True, 0)
        if p != 0 and p != _DM_W + _DM_E:
            m = p == _DM_W
    else:
        return
    n = True
    if c is not None:
        rx = getattr(c, "relx", None)
        if rx is not None:
            n = 0.5 >= rx
        elif b is not None:
            n = lt(k[0] if k is not None else b.x + b.w, l[0] if l is not None else c.x)
    if l is not None:
        c = _RS(l[0], l[1], 0, 0)
    elif c is not None:
        p = _rt_port_constraints(c, estyle, False, 0)
        if p != 0 and p != _DM_W + _DM_E:
            n = p == _DM_W
    if b is not None and c is not None:
        a = b.x if m else b.x + b.w
        by = b.rcy()
        kx = c.x if n else c.x + c.w
        cy = c.rcy()
        g = (a + (-seg if m else seg), by)
        ll = (kx + (-seg if n else seg), cy)
        if m == n:
            d = min(a, kx) - seg if m else max(a, kx) + seg
            e.append((d, by))
            e.append((d, cy))
        else:
            if lt(g[0], ll[0]) == m:
                d = by + (cy - by) / 2.0
                e.append(g)
                e.append((g[0], d))
                e.append((ll[0], d))
            else:
                e.append(g)
            e.append(ll)


def _rt_loop(estyle, b, c, ctrl, e, abs_pts):
    """mxEdgeStyle.Loop: a loop out of one side of the source and back. With both ends fixed it only
    passes the control points on; otherwise the first control point (when it lies outside the source)
    decides the side and the reach, else the style's direction (west unless set) and segment (10)."""
    if abs_pts[0] is not None and abs_pts[-1] is not None:
        for q in ctrl:
            e.append(tuple(q))
        return
    if b is None:
        return
    pt = ctrl[0] if ctrl else None
    if pt is not None and _rt_contains(b, pt[0], pt[1]):
        pt = None
    x = dx = y = dy = 0.0
    seg = _sv_num(estyle.get("segment"), 10.0)
    d = estyle.get("direction", "west")
    if d in ("north", "south"):
        x, dx = b.rcx(), seg
    else:
        y, dy = b.rcy(), seg
    if pt is None or pt[0] < b.x or pt[0] > b.x + b.w:
        if pt is not None:
            x = pt[0]
            dy = max(abs(y - pt[1]), dy)
        elif d == "north":
            y = b.y - 2 * dx
        elif d == "south":
            y = b.y + b.h + 2 * dx
        else:
            x = b.x - 2 * dy if d == "east" else b.x + b.w + 2 * dy
    else:
        x = b.rcx()
        dx = max(abs(x - pt[0]), dy)
        y = pt[1]
        dy = 0.0
    e.append((x - dx, y - dy))
    e.append((x + dx, y + dy))


def _rt_loop_enabled(st, ctrl, same):
    """mxGraphView.isLoopStyleEnabled: a loop router for an edge from a terminal to itself, with fewer
    than two control points and, under orthogonalLoop, no connection point on either end."""
    if len(ctrl) >= 2:
        return False
    ol = _js_val(st, "orthogonalLoop")
    if ol is not None and _js_true(ol) and any(
            _js_val(st, k + "X") is not None and _js_val(st, k + "Y") is not None for k in ("exit", "entry")):
        return False
    return bool(same)


_EDGE_STYLES = {"orthogonalEdgeStyle": _rt_orth, "elbowEdgeStyle": _rt_elbow, "sideToSideEdgeStyle": _rt_side_to_side,
                "topToBottomEdgeStyle": _rt_top_to_bottom, "segmentEdgeStyle": _rt_segment,
                "entityRelationEdgeStyle": _rt_entity_relation}



def _sv_num(v, default):
    return _f(v, default) if v not in (None, "") else default


def _dio_path(st, S, T, ctrl, term=None, S0=None, T0=None, same=False):
    """The polyline draw.io draws for an edge with style dict `st`, end states S and T (_RS, or None
    for a loose end), waypoints `ctrl` (absolute) and loose-end points `term` ({"sourcePoint": (x, y),
    "targetPoint": (x, y)}): terminal points, the style's router, floating ends. Raises
    NotImplementedError for what the port leaves out (the caller then draws its own simple route).
    S and T are the states of the sourcePort / targetPort cells when the style names them (what the
    routers and a floating end's perimeter use, as getTerminalPort), S0 and T0 the visible terminals
    themselves (what the fixed points and the aim of the other end use); they default to S and T."""
    term = term or {}
    S0 = S if S0 is None else S0
    T0 = T if T0 is None else T0
    if _js_is1(st, "fixedPointSpacing", 0):
        raise NotImplementedError("fixedPointSpacing")
    # `none` names no router in draw.io's registry: the edge is routed by its waypoints alone, but its
    # ends still go through the terminal-point pipeline (rotation, flips, ports), as with noEdgeStyle.
    name = None if st.get("noEdgeStyle") == "1" or st.get("edgeStyle") == "none" else st.get("edgeStyle")
    ctrl = list(ctrl)
    plain = _EDGE_STYLES.get(name)          # what isOrthogonal sees: the style as if no loop were met
    if name and plain is None:
        pass_name = name                    # an unknown router: only a loop can still be drawn
    else:
        pass_name = None
    if _rt_loop_enabled(st, ctrl, same):
        lname = st.get("loop")
        if lname is None or lname == "loop":
            fn = _rt_loop
        else:
            fn = _EDGE_STYLES.get(lname)
            if fn is None:
                raise NotImplementedError(lname)
    else:
        fn = plain
        if pass_name:
            raise NotImplementedError(pass_name)

    def fixed(pre, s):
        if s is not None and s.style.get("perimeter") == "centerPerimeter":
            return (s.cx(), s.cy())
        if s is not None and (_js_is1(s.style, "snapToPoint", 0) or _js_is1(st, "snapToPoint", 0)):
            raise NotImplementedError("snapToPoint")
        if s is not None and _js_val(st, pre + "X") is not None and _js_val(st, pre + "Y") is not None:
            return _rt_connection_point(s, st, pre)
        if s is None:
            return term.get("sourcePoint" if pre == "exit" else "targetPoint")
        return None
    p0, pn = fixed("exit", S0), fixed("entry", T0)
    if S0 is None and p0 is None or T0 is None and pn is None:
        raise NotImplementedError("dangling")
    ab = [p0, pn]
    if fn is not None:
        e = [p0]
        fn(st, S, T, ctrl, e, ab)
    else:
        e = [p0] + list(ctrl)
    e.append(pn)
    orth = _rt_is_orthogonal(st, plain)

    def nextpt(is_source, other):
        d = None
        if len(e) >= 2:
            d = e[min(1, len(e) - 1) if is_source else max(0, len(e) - 2)]
        if d is None and other is not None:
            d = (other.cx(), other.cy())
        return d
    if e[-1] is None and T is not None:
        e[-1] = _rt_floating(T, nextpt(False, S0), orth, st, False)
    if e[0] is None and S is not None:
        e[0] = _rt_floating(S, nextpt(True, T0), orth, st, True)
    if len(e) > 2 and (fn is _rt_elbow or fn is _rt_side_to_side or fn is _rt_top_to_bottom
                       or (fn is _rt_orth and not ctrl)):
        dup = lambda a, b: a is not None and b is not None and abs(a[0] - b[0]) < 0.01 and abs(a[1] - b[1]) < 0.01
        if any(dup(e[i - 1], e[i]) for i in range(1, len(e))):
            k = len(e) - 2
            while k > 0 and len(e) > 2:
                if dup(e[k], e[k + 1]) or dup(e[k], e[k - 1]):
                    e.pop(k)
                k -= 1
    if any(p is None for p in e):
        raise NotImplementedError("unresolved end")
    return [tuple(p) for p in e]



# ---- draw.io's own geometry (generator: tools/gen_svg_templates.py) ---------------------------
# draw.io paints a BPMN shape in layers; the table holds each layer's primitives as draw.io exports them.
# The placement rules (where a marker sits for a stroke width, how loop markers line up, the inset of an
# event inside a gateway) are ported from draw.io's Shapes.js; they are plain arithmetic.

_SVG_TABLES = None
# BEGIN SVG TEMPLATES (written by tools/gen_svg_templates.py --install; do not edit by hand)
_SVG_PACKED = (
    "eNrtPW1vG7nRfyUQ+nEt8J3cfLq2QIACTvH0uX5KcB8UWU2EkyWfJF9zuNx/78xwX0guV7uyJStqHSPyLOeFM8PhcMhdrX+f"
    "/N/k7cePk4fZ/suk+H3yr+VqNXk7+dO7STHZ7bebnxdwtd6sF5M/isnX3+qfSfGRFaz4yKf4i/0UwflW+pi8f/MD/Nz2fH6Y"
    "FEAPElJ9SINAoz/92Fzd3C/3i+1qCb8AwdllFR1yXN8P6UmqklyEp4wxXtzgb1GwqVJW/kQkU8a5b+CeMuDyVtyElzee4Sbg"
    "aD3Q00tAUAvvuO0mbWbTEv4VXtRNJCvVYYSwTL+p7dH45XvvuqQW3IzxX+mz/rl9dtvpg/g1aP53g2ZsQkliYWh8jxqnMX4e"
    "4bPbIz/PN5FenXXRpVO9psfX9HhselSvqWB8KjjjDHtaWijktJ46CEFjp2HkBf4K/4fI4eTz5v1FF57jf16T2EsnsSCq+FRX"
    "+LZNTKW0lRzqGhqUpK5NmQYuStSBunFEt+IzSC/2Ji83Sx6qNb6zXhXJMpAZiUy06nVVILW6jt3UzN6klyxz3MH5Fpk3174h"
    "/J6Xs2ysPGeCPC26D8fpMeF39LL85oKVfTG5m+2+TN7yqznGy2v8uky+np89P3r+l/b/8QHSC1SsvRNUTJ0pzNQK2J6IsrBT"
    "xwHiqnDT0kIZoItyajDlioLzqQMc0AOkXaGnGkAgUdhaFhz4QBQI4HoqLMgqgUlOnQUZ3CKeSQCdQAIjkJdphCH8UbhCalAC"
    "2l0lGHikxGbpmSQSUjOHBjYVBmHhsAeiAKXdVJUIKgvaSFJBSwA19eg0KG4MtWowDKYXiDQcbHUORcoSzEE9OQIgFeQp8oRB"
    "5cAV6DCNNksUVaIj0GlgHLWZyuLSQ+AGjh8NQigPQV9aVyBHfxClB4ndg0CmamJ0vJdAEEklqBZINlfdPzlsv5/PfPU3/uoK"
    "JiDEKU0xQ/OCYTyZqaGQoFCFqIKoVTTdNAa7cTDuNAWUgdik2aYweOCDm2mJc0ECHlCaQsJgs6VZa4mCo0SpkYQkwlzmliYC"
    "BD6R4GzVJEVXYh1JESS2nnPQ4CcSpAvuJz7M6EosJ1EO1jYMWMTDvCmnJBKmmKPZDY3VLOGUdDTpKTBx2Cl3pLIEkKEhJfpA"
    "OmAFT8FMR78xxFoObULCh0Rp2vo26gwUsh5iU1tW/iinljS0rgIl6uFBVbnNljVMIipYkt+IHJ3lKikV7J1NMHVJ1I0ar/Mx"
    "mI/bxXwfzscfo/mIs/OHrwDh79+q3/9e3sEc9vCXxfLzF5yhfn5uf4GZpCgpU1gzGqOfmkV+sGp5NyIBhF1IH+KwURa+KTe4"
    "fcZma6YXNffHs5p7+QO6owqgKhEKbyisuBIXfDC3pHLHNllZY44oDeYjnOAOl/UqmTgsFEpMGq6qZrCCEJQRtZdgEfZ5R9mm"
    "xhGUYDQROlrMS1JDeSEOYUvZizKtlb4XTDKYWiDNAUg531LO1tbriHme0h1wYISoutpyjZkerK4bwVF3rRahdqHWgTGBjYHp"
    "rT9CHylMzxbXL0OJ15ebJdZhZVV9YlJHAu9TdLHCggerHqqqNKeFweJCYNDAEotUPaXsjfVYqatCVVVaw2KlK2srFszqzq8v"
    "0q80ONxgt+8OVyLtVcAV03q1fGWKuiaz4KlZcfzVabLw7ek1OvHcp7pIUEEPEe5BRzsB2ln45grG9mQg3g8npWTBOXVKAgPC"
    "WPVBhjmEihjaECjcNlGUQ4kkfXKB7Ywg02guQcRSDFKrj1tb+Emp8JPYebUPKSmaNWYnLpNwtti93wkZ3CBYaqViiapLg0o5"
    "VRUzmioajmoZksVwM6J9SSWExzssdYyf1bizsbqenLKdpT3HEee/+nBFaxGEivQ7OAwDGDAIaxxaXIcotQncf9e1ZwXBCNAI"
    "457a4NZdNaCrIKiVTUWqqziQ2A3lVUGAYLijJohjWW+QQvj9JKwhwu8xgYQgmGg1oUP1PLff2gvsjMCg1dOWuIMgARBITDag"
    "rSBaXzwpri9lJQHjnkpoX4IjDCm3hoFGtqAj2NkalpjqK1jR7p3INRXyXoqHKb9XsKsyi4f9KYanF0RjatDQZw3jFPTkMKVl"
    "LYZg3YIKN3MAYvGEVBb9heclADEcVet3aaqgYwnsw/mxxtl2xLFejuJ7p3vSjuEcRbQ6eREdldIWZyxV0ATRVh4DXGCjLCu4"
    "pKKG6jG/l+5f3MYsdCfMeGAGhL2yPjANTiy/QBBYUpIpq3pQe0PxcK+yGWdJTVDlGF1lg5JOEp0/uEJQ+0VFSy9KEo3zHZsG"
    "JwPfnCrKTu898Jo/nBTea86fbRY08SGR0grOCbJovPapSkoPcToJxBwNDip1BfpaGwtnTseTCI6LkwvGT+WNjwxv20lMrsGd"
    "csij/n4L4DQWTA0O5kmIsgHKYi5vcHQi1t5UZLgKNkg6pWqRAsOwQTKsjlokhlmNE7gw9fApXKhaHMeRqHEmvBPqcLhqjMZV"
    "tkFpLAlbgZaHN1OFC/QQOr61GmgfWjZ1odGhk+mwugcXD4CJ7+laVfTeWxp/9RIHBkF4mZ4BTVABhvVwsDx5fxeZHi6WxBuP"
    "RGOKaSUfqhEmZrKBib2INHbKPItHXN4rts+OI4OhR0okPpJjp2wgRvqfUDhzUZTxDG4t8QpLpPPUSeHCkPelHDNULN+uBibh"
    "uGOC8V8dOrDwRdOgxLuSweImVGQLj1Y3rnsMTR67iVB0G6kHx3Db0dNfn5Ixjwvmd9yTw31MdugiTGxVhIq94foySaRdhNF4"
    "2ywvjW5j53VQfSEXImJbQ0zsn6ifPtWScTBhAo47MnWF0x31GBWbFONiT5jedF/p+Ox1//ZERzmL1Wr5sFscvov7w7zOdvM6"
    "3W3rlu1vmTzHkuHpQkGqO5EK8YMwJ9Mln/1P4ZAbMe1cnEOVYxzzUjoNqgKzJNClvTp93DwpXGT+huu7k9QJvO1RNpBtXZMG"
    "7YluTPb1nPOESwmPuVV7ivvSZ3DTu0u76aUCWpYpeJYDuuPLuForfHKzozWeGFSgKUFvehJVNcj20VRPYnRFIqsW0Qp1Ukt6"
    "/rNepSUThhrqAwXrjPbsDYkU1rfUZYkrcyMunco2Jz2aUvseTW+PXRO6djsJRU5M0+GyDsMwEDysbRAgTNlYLejSmyJ7PdPp"
    "kRuZ2JaaL7goDhs/FBRhY9JbZ3jT3romdO3uhFiXKQgxzfHoJ1TfHF5bLHcmHiUWSHjeMeTZ4cE8lsn4F85j717z2Gsee81j"
    "r3ls9An6yMebTfcAjrdxaEVuoIOQ5YdJldTFwBeAPzzt3O2yqp5nJyVzE6zNFMadt/pNlRCitFG2MOns6lC0zIqVOlkbUu4u"
    "SbA9caVIMmzK3iUJ9lXGJSm7wx6THD/Tz7xdPHksvHuNhfPHwum+YuIHQNjAC0HRELQrHq7GunTx+jmAloGfsocDHQ5jDyAb"
    "JY/6osOH59x6eXXU+ECz+XugaV1mg1WR1dVWM7FYUlNry1VinMGHIIIJZ8u4A6GSUlGXvgpzbVlWRslECZtUfaosg1JxpBuf"
    "EWnfkat4vGl6cV+d4otz9bR1rgizvsiWZqJU8eIANvfyWRfM/jKi0iZh0zkuy5OVrNNbQBxkAFPGQ9kxLtRM9HenRK+WAVto"
    "2wm/VvbhNLfBX4f32oZ35KTuSYvu4C5b5hqHduYixx60mgP7tcNPzDw191+1ke+eepPtOVvsvN5PGYiXV+bdU9/OiKESVJ1M"
    "9hwDBsa4fnrj4iRndRByPDkcq5HPeFHyj4NvmL5u+05XvEAij0uzICJtUsX1YjpCAlf1o1Ipx16P6qSDGm+V6BdyuOF7rWRe"
    "x/pKxvqlnkpQHfDwsz5nuaV4UIlTJL6o6+QFW12F4tdWnerk/1k5WipfffMmWrN+DA5WNZP1a706HCa8QxcIUvVdK9MtAMsA"
    "1Ae6sdlKsT2S6lhiw3Uy24nSykZblixHbcnLp97nrb7BIV/WYfnWgM3qgdaAbRAcFBa0Diopsmxd8GqGbOCYIDA3OK+VuVYZ"
    "TIgsOF5U6Hs50BpIMObgg3yBLtrmurV6oDXoNpCgc50FugSgPUKUHq+izhqZG5pAl8BxB538Hb4Z6fR7iPi9nke9y/AJr/s8"
    "x3s5cMJmtb9J3tiYMerFXhhUvU7BTumtM6IF6EvL1n/b2Ldw3UB8WhbVS47Kc9y+ukoTTv89TNH7Pcye721FHCxP3t9Fpofn"
    "fePwWQcI3dfhUtlY1YL+l4SCLJo/I0iOeJst98Kq+1SVKHawvRZzxDsozv32lcx7hQt8ZXk384i+1742/Drg1xn+nKt13GcF"
    "y0xfskenHmeObBv3JFLl7KOfP2H5F04/7cmj1XK9mM8eoHX3y+Nsuxi78TzyDdiNPzufk6tR+vYalX7mt7Qv6emXVfrZ73W/"
    "tNdPZMDttRtw9SF0ezEDnjFxb68xr99eY16/vca8fnu9k/L22vP67bXn9dtrz+u3x82Bo04m7nb4Q9t52gBwEegh6LLemwd7"
    "pQrh99y09T7yAYwjd4oX0vIMnpRSyvoJT3qxbUdXorjxJHT5Pbj2/Go/wdfHRER17s3prbXs2Ag5h8u/G+3P4vluwAzZMDKA"
    "LjMUV2VOe46fC6VeK4fi6Nw6Znx8SNdxDh7/TfDRz47c7dpztBd7g8/oTk84ufEN4Wxq20c+sIFPs4utR2VpL5tdvxMjnj8O"
    "pUv1Us7fb/VPhcDv2I4ehpuag4CLjch1m9M8O+X/N++G00046eoPWuo6eJqPRMcXKz7DEI5R7OIV5mV1e+Z4psQddMwdEo84"
    "ljn5wtW4N9xyhncS/e3Acy5jx6pwomTKkpFi2bGiXqueB9AHhvLM0frfYkptTKzM6KsO5031vt3gGZakqTHuH80d13907rye"
    "IuBOdGSRpEP8i1b+1nNHRIQYPvV48/4FRvdaXQD0t5O3v0/2n77tZ7ufv1XnfdDyMHmLf60aCHZz/ybLmma7eVzfLe5qIlHI"
    "DNFuvXyoKVShY4r5bLXqdGUyNJ2ubE5Q1JVLlNnO1rvZfL/crDs9lv2knY45OyA3UoAnPts9fnrYbuaL3a7rXdFL2lVA9ouN"
    "+1ch4f233WL763Le9Ip/h6Z2Nasp1k1H+FdwXIzeLuaL5a+tAPzTNjHFI/TRaMoLIQohY4r72fpxtmpoVIz99LhbrsGS/39c"
    "Nd0IXYhUz/l2+bBvCGwhIk0hEvatw8oY9TBrNJQs4Vr80qB4jJpv7hvPSpGwPX5qULKQKsbO7r5s5g1eB8jFBvScre9m20ZZ"
    "GcY+4Be/Ltb7v633B/F/36yXAYmNSeaz/fzLcv25FVFIF5N8whCLesmTpB0Vsoyp9l+2m3/HfSmWaNxGmArnx2L37R4GfvZ5"
    "8Y01BKJQMk/DGxpVKB3T7Jf3i20gBZSwOYpWhitUGVMsdpBRZjSpG0Ga9dI0onRi03yzvlsiyWwVCBKFlv10rTDIl4ltq+X6"
    "50CQyWBb9sTqxXa7CfyiXQ7dcicemc/W80VghGFZfMNvOp64f1hApox9asQBqlZW4q3d8nPkUKOy+JY/8eL942q/fFgFoWZM"
    "D0UrI/Em5BFYcxar911ZboCylZn4GOqK++V6tg+EWdZH0kixoac/N9PLhq79/PXb4ut8Bem1zd9WxgS1ng1exXgcm9Xia4MO"
    "nXrXpEBrChu66m7/bbl+eGzShg1TNSA3j/sQG2bruyZvujBT7xpq/DNDoZUPEN7wr0HLwqkOmodonaJ5xG066IjbJmge9+06"
    "6Ii7TNFR3yXroEPuksdoHttdig464pYpOu5bddARd+I1Httdmg464rYpOu7bddARd+s1wP8ZMZ9Wm3mV9nZfNtv9Yo3FSVBA"
    "+2qFsZ+AwxOzQWLeEP8TVs8R0kXMMNyDRIb5arbbLeep/OhmS0WvQno2TK8D+pwNOR6T8ozoxyLPBrJ2pwN/bimmVAN6YtcQ"
    "syOIs+pnGMqIgY1l+LVeK0JDq1sOnpCzhpAdJqS4uVvO7mFBz0ZNc+ZeMYiQgY1gkAFDb2y2R8gVl0q52BguiiH8EwYZ7wdG"
    "m4aMDZLNdr+t58PziduWeHAucYqU+XYDe6CDipYtHRumW27n9WrdEtY77oZYsICYDRH7vLL5mvNAc6pT0Yqalg3TUlR8ma3+"
    "9des1jkWlbCwkSx3m8dPq8Vfclk3PI6oWHTKwgZZIE7++OM/O2N06w=="
)
# END SVG TEMPLATES

_SVG_OUTLINES = ("standard", "eventInt", "eventNonint", "catching", "boundInt", "boundNonint", "throwing", "end")
_SVG_SYMBOLS = ("message", "timer", "escalation", "conditional", "link", "error", "cancel", "compensation",
                "signal", "multiple", "parallelMultiple", "terminate")
_SVG_MARKERS = ("service", "send", "receive", "user", "manual", "businessRule", "script")
_SVG_LOOPS = (("isLoopStandard", "std"), ("isLoopMultiParallel", "par"), ("isLoopMultiSeq", "seq"),
              ("isLoopComp", "comp"), ("isLoopSub", "sub"), ("isAdHoc", "adhoc"))


def _svg_tables():
    global _SVG_TABLES
    if _SVG_TABLES is None:
        _SVG_TABLES = json.loads(zlib.decompress(base64.b64decode("".join(_SVG_PACKED))).decode("utf-8"))
        # A throwing signal is filled with the stroke colour AND outlined in the fill colour; the
        # harvest recorded that outline as none.
        for key, layer in _SVG_TABLES["L"].items():
            # (the error symbol is the one that really is filled without an outline)
            if not key.startswith("es|") or not key.endswith("|1") or key == "es|error|1":
                continue
            for pid in layer["p"]:
                rec = _SVG_TABLES["P"][pid]
                if rec[0] == "path" and rec[1].get("fill") == "$S" and rec[1].get("stroke") == "none":
                    rec[1].update({"stroke": "$F", "stroke-miterlimit": "10"})
    return _SVG_TABLES


class _SvgCtx:
    """What the cell's style asks of every primitive of a shape."""

    def __init__(self, st, x, y, w, h):
        self.S = _sv_colour(st.get("strokeColor"), "#000000")
        self.F = _sv_colour(st.get("fillColor"), "#ffffff")
        self.sw = _sv_num(st.get("strokeWidth"), 1.0)
        self.dash = _sv_dash(dict(st, dashed="1"), self.sw)
        self.dashed = st.get("dashed") == "1"
        op = _sv_num(st.get("opacity"), 100.0) / 100.0
        self.fa = _sv_alpha(st.get("fillColor"))
        self.sa = _sv_alpha(st.get("strokeColor"))
        self.fop = op * _sv_num(st.get("fillOpacity"), 100.0) / 100.0
        self.sop = op * _sv_num(st.get("strokeOpacity"), 100.0) / 100.0
        rot = _sv_num(st.get("rotation"), 0.0)
        self.rot = "rotate(%s,%s,%s)" % (_fx(rot), _fx(x + w / 2), _fx(y + h / 2)) if rot else None


def _svg_apply(e, ctx, dash_ok=True):
    """Style-driven attributes on one drawn element: dash, opacity, rotation."""
    if e.get("stroke", "none") != "none":
        if dash_ok and ctx.dashed and "stroke-dasharray" not in e.attrib:
            e.set("stroke-dasharray", ctx.dash)
        so = ctx.sop * (ctx.sa if ctx.sa is not None and e.get("stroke") == ctx.S else
                        ctx.fa if ctx.fa is not None and e.get("stroke") == ctx.F else 1.0)
        if so != 1:
            e.set("stroke-opacity", _fx(so))
    if e.get("fill", "none") != "none":
        fo = ctx.fop * (ctx.fa if ctx.fa is not None and e.get("fill") == ctx.F else
                        ctx.sa if ctx.sa is not None and e.get("fill") == ctx.S else 1.0)
        if fo != 1:
            e.set("fill-opacity", _fx(fo))
    if ctx.rot:
        e.set("transform", ctx.rot)


def _svg_rec(g, rec, vals, ctx, scale_sw):
    """One template primitive, numbers filled in, styled."""
    tag, attrs, tmpl, swf = rec[0], rec[1], rec[4], rec[5]
    at, it = {}, iter(vals)
    inherent_dash = False
    for k, v in attrs.items():
        if k.startswith("@"):
            at[k[1:]] = _fx(next(it))
        elif k == "dash":
            inherent_dash = True
        else:
            at[k] = {"$S": ctx.S, "$F": ctx.F}.get(v, v)
    if tag == "path":
        at["d"] = re.sub("@", lambda m: _fx(next(it)), tmpl)
    elif tag in ("polygon", "polyline"):
        at["points"] = " ".join("%s,%s" % (_fx(a), _fx(b)) for a, b in zip(it, it))
    e = ET.SubElement(g, tag, at)
    if at.get("stroke", "none") != "none":
        w_ = swf * (ctx.sw if scale_sw else 1.0)
        if abs(w_ - 1.0) > 1e-9:
            e.set("stroke-width", _fx(w_))
    if inherent_dash:
        e.set("stroke-dasharray", ctx.dash if ctx.dashed else _sv_dash({"dashed": "1"}, ctx.sw))
    return e


def _svg_layer(out, g, key, box, p, shift, ctx, dash_ok=True, scale_sw=None):
    """Draw layer `key` of the table into box (x, y, w, h); p: the layer's size parameter (corner radius,
    fold size, cylinder cap); shift: (dx, dy) of placement. False when the table has no such layer."""
    t = _svg_tables()
    L = t["L"].get(key)
    if not L:
        return False
    x, y, w, h = box
    dx, dy = shift
    for pid in L["p"]:
        rec = t["P"][pid]
        vals = []
        for kd, c in zip(rec[2], rec[3]):
            a, b, cc = (c[0], c[1], c[2]) if isinstance(c, list) else (0.0, c, 0.0)
            if kd in "xr":
                v = a * w + cc * p + b
            else:
                v = a * h + cc * p + b
            if kd == "x":
                v += x + dx
            elif kd == "y":
                v += y + dy
            vals.append(v)
        e = _svg_rec(g, rec, vals, ctx, L["sc"] if scale_sw is None else scale_sw)
        _svg_apply(e, ctx, dash_ok)
    return True


def _gw_symbol_points(sym, w, h):
    """mxBpmnShape.symbols exclusiveGw / parallelGw / complexGw / star, as fractions of w and h."""
    if sym == "exclusiveGw":
        f = [(.105, 0), (.5, .38), (.895, 0), (1, .11), (.6172, .5), (1, .89), (.895, 1), (.5, .62),
             (.105, 1), (0, .89), (.3808, .5), (0, .11)]
    elif sym == "parallelGw":
        f = [(.38, 0), (.62, 0), (.62, .38), (1, .38), (1, .62), (.62, .62), (.62, 1), (.38, 1),
             (.38, .62), (0, .62), (0, .38), (.38, .38)]
    elif sym == "complexGw":
        f = [(0, .44), (.36, .44), (.1, .18), (.18, .1), (.44, .36), (.44, 0), (.56, 0), (.56, .36),
             (.82, .1), (.9, .18), (.64, .44), (1, .44), (1, .56), (.64, .56), (.9, .82), (.82, .9),
             (.56, .64), (.56, 1), (.44, 1), (.44, .64), (.18, .9), (.1, .82), (.36, .56), (0, .56)]
    else:    # star: drawn in a box moved by (w/5, h/6) and scaled .6 x 2/3
        return [(a * w * .6 + w / 5.0, b * h * 2 / 3.0 + h / 6.0) for a, b in (
            (0, .25), (1 / 3., .25), (.5, 0), (2 / 3., .25), (1, .25), (5 / 6., .5), (1, .75), (2 / 3., .75),
            (.5, 1), (1 / 3., .75), (0, .75), (1 / 6., .5))]
    return [(a * w, b * h) for a, b in f]


def _svg_event_layers(out, g, st, box, ctx, scale_sw=True, dash_ok=True):
    outline = st.get("outline", "none")
    if outline in _SVG_OUTLINES:
        _svg_layer(out, g, "eo|" + outline, box, 0, (0, 0), ctx, dash_ok, scale_sw)
    sym = st.get("symbol")
    inv = 1 if outline in ("throwing", "end") else 0
    if sym in _SVG_SYMBOLS:
        _svg_layer(out, g, "es|%s|%d" % (sym, inv), box, 0, (0, 0), ctx, dash_ok, scale_sw)
    elif sym in ("exclusiveGw", "parallelGw", "complexGw", "star"):
        x, y, w, h = box
        if sym == "exclusiveGw":      # moved right by .12 w and .76 as wide
            x, w = x + .12 * w, .76 * w
        # the gateway marks are filled with the stroke colour and outlined in the fill colour (the
        # other way round when the outline is throwing or end); the star is filled with the stroke colour
        fill, stroke = (ctx.F, ctx.S) if inv else (ctx.S, ctx.F)
        if sym == "star":
            fill, stroke = ctx.S, ctx.S
        pts = [(x + a, y + b) for a, b in _gw_symbol_points(sym, w, h)]
        e = ET.SubElement(g, "path", {"d": "M " + " L ".join("%s %s" % (_fx(a), _fx(b)) for a, b in pts) + " Z",
                                      "fill": fill, "stroke": stroke, "stroke-miterlimit": "10"})
        if ctx.sw != 1 and scale_sw:
            e.set("stroke-width", _fx(ctx.sw))
        _svg_apply(e, ctx, dash_ok)


_TEMPLATE_SHAPES = ("mxgraph.bpmn.task2", "mxgraph.bpmn.event", "mxgraph.bpmn.gateway2",
                    "mxgraph.bpmn.data2", "mxgraph.bpmn.shape", "mxgraph.bpmn.task",
                    "datastore", "partialRectangle")


def _bpmn_shape(g, st, x, y, w, h):
    """The shape of a vertex, composed of draw.io's harvested layers. False when the table has no
    such shape (the caller then draws it plain)."""
    out = None
    shape = st.get("shape", "")
    ctx = _SvgCtx(st, x, y, w, h)
    sw = ctx.sw
    box = (x, y, w, h)
    if shape == "mxgraph.bpmn.task2":
        typ = st.get("bpmnShapeType", "task")
        typ = typ if typ in ("task", "call", "transaction", "subprocess") else "task"
        rs = st.get("rectStyle", "square")
        rs = rs if rs in ("rounded", "snip") else "square"
        p = max(0.0, min(_sv_num(st.get("size"), 10.0), w / 2.0, h / 2.0))
        _svg_layer(out, g, "tb|%s|%s" % (typ, rs), box, p, (0, 0), ctx)
        m = 14 + 0.5 * sw
        if typ == "call":
            m = 14 + 2 * sw
        if typ == "transaction":
            m += _sv_num(st.get("indent"), 3.0)
        loops = [k for flag, k in _SVG_LOOPS if st.get(flag) == "1"]
        n = len(loops)
        for i, k in enumerate(loops):
            _svg_layer(out, g, "tl|" + k, box, 0, (14 * i - 7 * n + 7, -(m - 14.5)), ctx, dash_ok=False)
        mk = st.get("taskMarker", "abstract")
        b0 = 2 * sw if typ == "call" else 0.5 * sw
        if mk in _SVG_MARKERS:
            _svg_layer(out, g, "tm|" + mk, box, 0, (b0 - 0.5, b0 - 0.5), ctx, dash_ok=False)
        # draw.io's task also paints event notation (outline + symbol) in a 20 x 20 box, last, unscaled
        # draw.io's canvas keeps the colours the markers left behind: no fill at first, the fill colour
        # after an ad-hoc or service marker, the stroke colour after a user marker; send swaps both
        fs_, ss_ = "none", ctx.S
        if st.get("isAdHoc") == "1":
            fs_ = ctx.F
        if mk == "service":
            fs_ = ctx.F
        elif mk == "send":
            fs_, ss_ = ctx.S, ctx.F
        elif mk == "user":
            fs_ = ctx.S
        nctx = _SvgCtx(st, x, y, w, h)
        nctx.S, nctx.F = ss_, fs_
        lk = (b0 + 4) if mk in ("send", "receive") else 0     # the send/receive marker leaves its translation set
        _svg_event_layers(out, g, st, (x + b0 + lk, y + b0 + lk, 20, 20), nctx, scale_sw=False, dash_ok=False)
        return True
    if shape == "mxgraph.bpmn.event":
        _svg_event_layers(out, g, st, box, ctx)
        return True
    if shape == "mxgraph.bpmn.shape":
        # mxBpmnShape: a background (none or the gateway diamond), then the outline and the symbol,
        # which sit in the middle half of the box for a gateway
        inner = box
        if st.get("background") == "gateway":
            e = ET.SubElement(g, "path", {"d": "M %s %s L %s %s L %s %s L %s %s Z" % tuple(
                _fx(v) for v in (x + w / 2, y, x + w, y + h / 2, x + w / 2, y + h, x, y + h / 2)),
                "fill": ctx.F, "stroke": ctx.S, "stroke-miterlimit": "10"})
            if ctx.sw != 1:
                e.set("stroke-width", _fx(ctx.sw))
            _svg_apply(e, ctx)
            inner = (x + w / 4.0, y + h / 4.0, w / 2.0, h / 2.0)
        _svg_event_layers(out, g, st, inner, ctx)
        return True
    if shape == "mxgraph.bpmn.task":
        # the legacy task: a plain (never rounded) rectangle with a marker in its corner
        e = ET.SubElement(g, "rect", {"x": _fx(x), "y": _fx(y), "width": _fx(w), "height": _fx(h),
                                      "fill": ctx.F, "stroke": ctx.S})
        if ctx.sw != 1:
            e.set("stroke-width", _fx(ctx.sw))
        _svg_apply(e, ctx)
        loops = [k for flag, k in _SVG_LOOPS if st.get(flag) == "1"]
        for i, k in enumerate(loops):
            _svg_layer(out, g, "tl|" + k, box, 0, (14 * i - 7 * len(loops) + 7, 1 - 0.5 * sw),
                       ctx, dash_ok=False)
        mk = st.get("taskMarker", "abstract")
        if mk in _SVG_MARKERS:
            _svg_layer(out, g, "tm|" + mk, box, 0, (-0.5, -0.5), ctx, dash_ok=False, scale_sw=True)
        return True
    if shape == "mxgraph.bpmn.gateway2":
        _svg_layer(out, g, "gd", box, 0, (0, 0), ctx)
        gt = st.get("gwType", "event")
        if gt == "event":
            if st.get("outline", "none") != "none":
                inner = (x + 0.2 * w, y + 0.2 * h, 0.6 * w, 0.6 * h)
                _svg_event_layers(out, g, st, inner, ctx)
        elif gt in ("exclusive", "parallel", "complex"):
            _svg_layer(out, g, "gx|" + gt, box, 0, (0, 0), ctx)
        return True
    if shape == "mxgraph.bpmn.data2":
        p = max(0.0, min(_sv_num(st.get("size"), 30.0), w, h))
        _svg_layer(out, g, "db", box, p, (0, 0), ctx)
        d = 0.5 * (sw - 1)
        tr = st.get("bpmnTransferType")
        if tr in ("input", "output"):
            _svg_layer(out, g, "dt|" + tr, box, 0, (d, d), ctx, dash_ok=False)
        if st.get("isCollection") == "1":
            _svg_layer(out, g, "dc", box, 0, (0, -d), ctx, dash_ok=False)
        return True
    if shape == "datastore":
        cap = min(h / 2.0, int(h / 8.0 + 0.5) + sw - 1)
        _svg_layer(out, g, "st", box, cap, (0, 0), ctx)
        return True
    if shape == "partialRectangle":
        key = "pr|" + "".join("0" if st.get(k) == "0" else "1" for k in ("top", "left", "bottom", "right"))
        if _svg_layer(out, g, key, box, 0, (0, 0), ctx):
            return True
    return False


def _sv_head_extra(g, kind, filled, size, sw, tip, u, S, source, fillcol):
    """The markers draw.io registers outside the harvested table (shapes-*.js and Graph.js): entity
    relation, SysML and Mermaid ends, baseDash, manyOptional, openAsync, circlePlus. Each is a port of
    its mxMarker function, with draw.io's own names for the arithmetic: (m, n) is the unit vector
    scaled by size + stroke width + 1, p the radius. Returns how far the line stops short of `tip`, or
    None when `kind` is not one of them."""
    ux, uy = -u[0], -u[1]          # draw.io's unit vector points INTO the tip
    bx, by = tip
    k = sw
    m, n = ux * (size + k + 1), uy * (size + k + 1)
    p = size / 2.0
    pe = [bx, by]

    def path(d, fill="none"):
        e = ET.SubElement(g, "path", {"d": d, "fill": fill, "stroke": S, "stroke-miterlimit": "10"})
        if sw != 1:
            e.set("stroke-width", _fx(sw))
        return e

    def circle(cx, cy, r, fill):
        e = ET.SubElement(g, "ellipse", {"cx": _fx(cx), "cy": _fx(cy), "rx": _fx(r), "ry": _fx(r),
                                         "fill": fill, "stroke": S})
        if sw != 1:
            e.set("stroke-width", _fx(sw))

    def poly(*pts, close=False):
        d = "M " + " L ".join("%s %s" % (_fx(a), _fx(b)) for a, b in pts)
        return d + (" Z" if close else "")

    def lines(*segs):          # separate two-point strokes in one path
        return " ".join("M %s %s L %s %s" % (_fx(a[0]), _fx(a[1]), _fx(b[0]), _fx(b[1])) for a, b in segs)
    one = lambda: ((bx - m / 2 - n / 2, by - n / 2 + m / 2), (bx - m / 2 + n / 2, by - n / 2 - m / 2))
    two = lambda: ((bx - m - n / 2, by - n + m / 2), (bx - m + n / 2, by - n - m / 2))
    crow = lambda: [(bx + n / 2, by - m / 2), (bx - m, by - n), (bx - n / 2, by + m / 2)]
    if kind == "ERone":
        path(lines(one()))
    elif kind == "ERmandOne":
        path(lines(one(), two()))
    elif kind == "ERmany":
        path(poly(*crow()))
    elif kind == "ERoneToMany":
        path(lines(two()) + " " + poly(*crow()))
    elif kind in ("ERzeroToMany", "ERzeroToOne"):
        if not filled:
            pe = [bx - (2 * m - ux * k / 2), by - (2 * n - uy * k / 2)]
        circle(bx - 1.5 * m, by - 1.5 * n, p, "#ffffff" if filled else "none")
        if kind == "ERzeroToMany":
            d = poly(*crow())
            if not filled:
                d += " " + lines(((bx - m, by - n), (bx, by)))
        else:
            d = lines(((bx - m / 2 - n / 2, by - n / 2 + m / 2), (bx - m / 2 + n / 2, by - n / 2 - m / 2)))
            if not filled:
                d += " " + lines(((bx - m - ux * k / 2, by - n - uy * k / 2), (bx, by)))
        path(d)
    elif kind == "baseDash":
        path(lines(((bx - n / 2, by + m / 2), (bx + n / 2, by - m / 2))))
    elif kind == "manyOptional":
        pe = [bx - (2 * m - ux * k / 2), by - (2 * n - uy * k / 2)]
        circle(bx - 1.5 * m, by - 1.5 * n, p, S if filled else "none")
        path(lines(((bx, by), (bx - m, by - n))) + " " + poly((bx + n / 2, by - m / 2), (bx - m, by - n),
                                                              (bx - n / 2, by + m / 2)))
    elif kind == "openAsync":
        a, c = ux * (size + k), uy * (size + k)
        tipx = (bx - a - c / 2, by - c + a / 2) if source else (bx + c / 2 - a, by - c - a / 2)
        path(lines(((bx, by), tipx)))
    elif kind in ("mermaidExtension", "mermaidDiamond"):
        h = 17.0 / 6.0
        a, c = ux * (size + k), uy * (size + k)
        pe = [bx - a, by - c]
        if kind == "mermaidExtension":
            d = poly((bx, by), (bx - a - c / h, by - c + a / h), (bx - a + c / h, by - c - a / h), close=True)
        else:
            d = poly((bx, by), (bx - a / 2 - c / h, by - c / 2 + a / h), (bx - a, by - c),
                     (bx - a / 2 + c / h, by - c / 2 - a / h), close=True)
        path(d, S if filled else "none")
    elif kind == "circlePlus":
        # the circle marker, then a plus across it
        extra = _sv_head(None, g, "circle", filled, size, sw, tip, u, S)
        pe = [bx - ux * extra, by - uy * extra]
        ua, la = ux * (size + 2 * k), uy * (size + 2 * k)
        path(lines(((bx - ux * k, by - uy * k), (bx - 2 * ua + ux * k, by - 2 * la + uy * k)),
                   ((bx - ua - la + uy * k, by - la + ua - ux * k), (bx + la - ua - uy * k, by - la - ua + ux * k))))
    elif kind == "sysMLFound":
        circle(bx - 0.5 * m, by - 0.5 * n, p, S)
    elif kind == "sysMLLost":
        path(poly((bx - 1.5 * m - n / 2, by - 1.5 * n + m / 2), (bx - m / 2, by - n / 2),
                  (bx - 1.5 * m + n / 2, by - 1.5 * n - m / 2)))
        circle(bx - 0.5 * m, by - 0.5 * n, p, S)
    elif kind == "sysMLPackCont":
        path(lines(one()))
        circle(bx - 0.5 * m, by - 0.5 * n, p, "none")
    elif kind == "sysMLReqInt":
        circle(bx - 0.5 * m, by - 0.5 * n, p, fillcol or "none")
    elif kind == "sysMLProvInt":
        path("M %s %s A %s %s 0 0 1 %s %s" % (_fx(bx - n / 2), _fx(by + m / 2), _fx(p), _fx(p),
                                              _fx(bx + n / 2), _fx(by - m / 2)), fillcol or "none")
    elif kind == "sysMLx":
        path(lines(((bx - m / 2 - n / 2, by - n / 2 + m / 2), (bx + m / 2 + n / 2, by + n / 2 - m / 2)),
                   ((bx + m / 2 - n / 2, by + n / 2 + m / 2), (bx - m / 2 + n / 2, by - n / 2 - m / 2))))
    else:
        return None
    return math.hypot(pe[0] - bx, pe[1] - by)


def _sv_head(out, g, kind, fill, size, sw, P, u, S, source=False, fillcol=None):
    """The arrowhead of draw.io at line end P (u: unit vector from P along the line).
    Returns how far the line stops short of P. A marker draw.io does not register draws nothing
    (and leaves the line whole), as in draw.io."""
    if kind in (None, "none", ""):
        return 0.0
    t = _svg_tables()
    rec = t["A"].get("%s|%d" % (kind, 1 if fill else 0))
    if rec is None:
        got = _sv_head_extra(g, kind, fill, size, sw, P, u, S, source, fillcol)
        return got or 0.0
    nx, ny = u[1], -u[0]
    ctx = _SvgCtx({"strokeColor": S, "strokeWidth": str(sw)}, 0, 0, 0, 0)
    for pid in rec["p"]:
        r = t["P"][pid]
        vals = []
        for kd, c in zip(r[2], r[3]):
            a, b, cc = (c[0], c[1], c[2]) if isinstance(c, list) else (0.0, c, 0.0)
            vals.append(a * size + b + cc * sw)
        outv, i, kinds = [], 0, r[2]
        while i < len(kinds):
            if kinds[i] == "d":           # (distance back from the tip, across) -> page coordinates
                d_, s_ = vals[i], vals[i + 1]
                if source and kind == "async":
                    s_ = -s_      # the async head turns to the other side at a line's start
                outv += [P[0] + u[0] * d_ + nx * s_, P[1] + u[1] * d_ + ny * s_]
                i += 2
            else:
                outv.append(vals[i])
                i += 1
        e = _svg_rec(g, r, outv, ctx, False)
        if sw != 1:
            e.set("stroke-width", _fx(sw))
    a, b, cc = rec["shorten"]
    return a * size + b + cc * sw




def _sv_rotate(p, c, deg):
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)
    dx, dy = p[0] - c[0], p[1] - c[1]
    return (c[0] + dx * ca - dy * sa, c[1] + dx * sa + dy * ca)



def _curved_path(pts):
    """A polyline smoothed the way mxPolyline.paintCurvedLine does: a quadratic bend through each
    inner point, between the midpoints of its two segments."""
    p = [(float(a), float(b)) for a, b in pts]
    d = ["M %s %s" % (_fx(p[0][0]), _fx(p[0][1]))]
    for i in range(1, len(p) - 2):
        mx, my = (p[i][0] + p[i + 1][0]) / 2.0, (p[i][1] + p[i + 1][1]) / 2.0
        d.append("Q %s %s %s %s" % (_fx(p[i][0]), _fx(p[i][1]), _fx(mx), _fx(my)))
    a, b = p[-2], p[-1]
    d.append("Q %s %s %s %s" % (_fx(a[0]), _fx(a[1]), _fx(b[0]), _fx(b[1])))
    return " ".join(d)


def _sv_rounded_path(pts, arc):
    """A polyline with rounded corners the way draw.io's mxShape.addPoints draws it (quadratic bends)."""
    p = [(float(a), float(b)) for a, b in pts]
    d = ["M %s %s" % (_fx(p[0][0]), _fx(p[0][1]))]
    pt = p[0]
    i = 1
    n = len(p)
    while i < n - 1:
        tmp = p[i]
        dx, dy = pt[0] - tmp[0], pt[1] - tmp[1]
        if dx != 0 or dy != 0:
            dist = math.hypot(dx, dy)
            x1 = tmp[0] + dx * min(arc, dist / 2) / dist
            y1 = tmp[1] + dy * min(arc, dist / 2) / dist
            d.append("L %s %s" % (_fx(x1), _fx(y1)))
            nxt = p[(i + 1) % n]
            while i < n - 2 and _jr(nxt[0] - tmp[0]) == 0 and _jr(nxt[1] - tmp[1]) == 0:
                nxt = p[(i + 2) % n]
                i += 1
            dx, dy = nxt[0] - tmp[0], nxt[1] - tmp[1]
            dist = max(math.hypot(dx, dy), 1)
            x2 = tmp[0] + dx * min(arc, dist / 2) / dist
            y2 = tmp[1] + dy * min(arc, dist / 2) / dist
            d.append("Q %s %s %s %s" % (_fx(tmp[0]), _fx(tmp[1]), _fx(x2), _fx(y2)))
            tmp = (x2, y2)
        else:
            d.append("L %s %s" % (_fx(tmp[0]), _fx(tmp[1])))
        pt = tmp
        i += 1
    d.append("L %s %s" % (_fx(p[-1][0]), _fx(p[-1][1])))
    return " ".join(d)



def _sv_shape_turn(st, x, y, wd, ht, rot_deg, is_pool=False):
    """mxShape's turn of a vertex: (None, box) for a shape that is only rotated (or left alone), else
    ((angle, svg transform), painted box). Mirrors mxShape.paint, getShapeRotation and
    mxSvgCanvas2D.rotate (angle turned the other way when exactly one flip is on)."""
    d = st.get("direction")
    fh, fv = _js_is1(st, "flipH", 0), _js_is1(st, "flipV", 0)
    inv = d in ("north", "south")
    ang = {"north": 270, "west": 180, "south": 90}.get(d, 0)
    if is_pool or not (ang or fh or fv):
        return None, (x, y, wd, ht)
    if inv:
        fh, fv = fv, fh
    box = (x + (wd - ht) / 2.0, y - (wd - ht) / 2.0, ht, wd) if inv else (x, y, wd, ht)
    cx, cy = box[0] + box[2] / 2.0, box[1] + box[3] / 2.0
    theta = rot_deg + ang
    tf = ""
    if fh and fv:
        theta += 180
    elif fh or fv:
        gx, ky = (cx if fh else 0), (cy if fv else 0)
        tf += "translate(%s,%s)scale(%s,%s)translate(%s,%s)" % (_fx(gx), _fx(ky), "-1" if fh else "1",
                                                              "-1" if fv else "1", _fx(-gx), _fx(-ky))
        theta = -theta
    if theta:
        tf += "rotate(%s,%s,%s)" % (_fx(theta), _fx(cx), _fx(cy))
    return (theta, tf or None), box




def _am_colour(v, default):
    """A draw.io colour as an SVG paint, (paint, opacity or None)."""
    if v is None or v in ("default", ""):
        return default, None
    paint, alpha = _colour_a(v, default)
    return (paint or "none"), alpha


class _Pen:
    """Records what one draw.io icon routine draws, as SVG path primitives."""

    def __init__(self, dashed=False):
        self.prims, self.d = [], []
        self.tx = self.ty = 0.0
        self.width, self.round, self.dashed, self.use_ink = 1.0, False, dashed, False
        self.fixed = False

    def begin(self):
        self.d = []

    def tr(self, x, y):
        self.tx += x
        self.ty += y

    def _p(self, x, y):
        return "%s %s" % (_n(x + self.tx), _n(y + self.ty))

    def M(self, x, y):
        self.d.append("M" + self._p(x, y))

    def L(self, x, y):
        self.d.append("L" + self._p(x, y))

    def C(self, x1, y1, x2, y2, x, y):
        self.d.append("C%s %s %s" % (self._p(x1, y1), self._p(x2, y2), self._p(x, y)))

    def A(self, rx, ry, rot, large, sweep, x, y):
        self.d.append("A%s %s %s %s %s %s" % (_n(rx), _n(ry), _n(rot), large, sweep, self._p(x, y)))

    def Z(self):
        self.d.append("Z")

    def R(self, x, y, w, h):
        self.begin()
        self.M(x, y), self.L(x + w, y), self.L(x + w, y + h), self.L(x, y + h), self.Z()

    def RR(self, x, y, w, h, rx, ry):
        self.begin()
        self.M(x + rx, y), self.L(x + w - rx, y), self.A(rx, ry, 0, 0, 1, x + w, y + ry)
        self.L(x + w, y + h - ry), self.A(rx, ry, 0, 0, 1, x + w - rx, y + h)
        self.L(x + rx, y + h), self.A(rx, ry, 0, 0, 1, x, y + h - ry)
        self.L(x, y + ry), self.A(rx, ry, 0, 0, 1, x + rx, y), self.Z()

    def E(self, x, y, w, h):
        self.begin()
        # starts at 3 o'clock, clockwise, like an SVG <ellipse> (where dashes begin)
        self.M(x + w, y + h / 2.0), self.A(w / 2.0, h / 2.0, 0, 1, 1, x, y + h / 2.0)
        self.A(w / 2.0, h / 2.0, 0, 1, 1, x + w, y + h / 2.0), self.Z()

    def ink(self):
        self.use_ink = True

    def sw(self, m, fixed=False):
        """Stroke width of what follows: m times the style's strokeWidth, or, when fixed, exactly m
        (draw.io's setStrokeWidth(m), which ignores the style)."""
        self.width, self.fixed = m, fixed

    def cap(self):
        self.round = True

    def dash(self, on):
        self.dashed = on

    def _emit(self, mode):
        self.prims.append(dict(d="".join(self.d), mode=mode, w=self.width, round=self.round,
                               dashed=self.dashed, ink=self.use_ink, fixed=self.fixed))

    def fs(self):
        self._emit("fs")

    def s(self):
        self._emit("s")

    def f(self):
        self._emit("f")


def _ic_component(p, b, c):
    p.R(.25*b,0,.75*b,c); p.fs()
    p.R(0,.25*c,.5*b,.15*c); p.fs()
    p.R(0,.6*c,.5*b,.15*c); p.fs()

def _ic_collaboration(p, b, c):
    p.E(0,0,.6*b,c); p.fs()
    p.E(.4*b,0,.6*b,c); p.fs()

def _ic_interface(p, b, c):
    p.E(.5*b,0,.5*b,c); p.fs()
    p.begin(); p.M(0,.5*c); p.L(.5*b,.5*c); p.s()

def _ic_facility(p, b, c):
    p.begin(); p.M(0,c); p.L(0,0); p.L(.13*b,0); p.L(.13*b,.7*c); p.L(.42*b,.55*c)
    p.L(.42*b,.7*c); p.L(.71*b,.55*c); p.L(.71*b,.7*c); p.L(b,.55*c); p.L(b,c); p.Z(); p.fs()

def _ic_function(p, b, c):
    p.begin(); p.M(.5*b,0); p.L(b,.2*c); p.L(b,c); p.L(.5*b,.8*c); p.L(0,c); p.L(0,.2*c); p.Z()
    p.fs()

def _ic_gap(p, b, c):  # the gap icon shape (ellipse filled)
    p.dash(False); p.tr(0,2); c -= 4; p.E(.15*b,0,.7*b,c); p.fs()
    p.begin(); p.M(0,.35*c); p.L(b,.35*c); p.M(0,.65*c); p.L(b,.65*c); p.s()

def _ic_gap_fg(p, b, c):  # the icon inside the full gap shape (ellipse only stroked)
    p.dash(False); p.tr(0,2); c -= 4; p.E(.15*b,0,.7*b,c); p.s()
    p.begin(); p.M(0,.35*c); p.L(b,.35*c); p.M(0,.65*c); p.L(b,.65*c); p.s()

def _ic_interaction(p, b, c):
    p.begin(); p.M(.55*b,0); p.A(.45*b,.5*c,0,0,1,.55*b,c); p.Z(); p.M(.45*b,0)
    p.A(.45*b,.5*c,0,0,0,.45*b,c); p.Z(); p.fs()

def _ic_location(p, b, c):
    p.tr(3,0); b -= 6; p.begin(); p.M(.5*b,0); p.C(.2842*b,0,0,.1006*c,0,.3001*c)
    p.C(0,.4071*c,.0776*b,.4777*c,.1524*b,.5485*c); p.C(.2901*b,.6788*c,.4275*b,.7993*c,.5*b,c)
    p.C(.5725*b,.7993*c,.7099*b,.6788*c,.8476*b,.5485*c); p.C(.9224*b,.4777*c,b,.4071*c,b,.3001*c)
    p.C(b,.1006*c,.7158*b,0,.5*b,0); p.Z(); p.fs()

def _ic_service(p, b, c):
    d=max(b-.5*c,.5*b); b=min(.5*c,.5*b); p.begin(); p.M(d,0); p.A(.5*c,.5*c,0,0,1,d,c); p.L(b,c)
    p.A(.5*c,.5*c,0,0,1,b,0); p.Z(); p.fs()

def _ic_equipment(p, b, c):
    p.begin(); p.M(.72*b,.38*c); p.C(.78*b,.38*b,.85*b,.34*c,.85*b,.26*c)
    p.C(.85*b,.18*b,.78*b,.14*c,.73*b,.14*c); p.C(.64*b,.14*b,.59*b,.2*c,.59*b,.26*c)
    p.C(.59*b,.33*c,.65*b,.38*b,.72*b,.38*c); p.Z(); p.M(.68*b,.52*c); p.L(.67*b,.45*c)
    p.L(.61*b,.43*c); p.L(.56*b,.48*c); p.L(.5*b,.42*c); p.L(.54*b,.36*c); p.L(.52*b,.31*c)
    p.L(.45*b,.31*c); p.L(.45*b,.22*c); p.L(.52*b,.21*c); p.L(.54*b,.16*c); p.L(.5*b,.11*c)
    p.L(.56*b,.05*c); p.L(.62*b,.09*c); p.L(.67*b,.07*c); p.L(.68*b,0); p.L(.77*b,0)
    p.L(.78*b,.07*c); p.L(.83*b,.09*c); p.L(.89*b,.05*c); p.L(.95*b,.11*c); p.L(.91*b,.16*c)
    p.L(.93*b,.21*c); p.L(b,.22*c); p.L(b,.31*c); p.L(.93*b,.31*c); p.L(.91*b,.36*c)
    p.L(.95*b,.41*c); p.L(.89*b,.47*c); p.L(.83*b,.43*c); p.L(.78*b,.45*c); p.L(.77*b,.52*c)
    p.L(.68*b,.52*c); p.Z(); p.M(.36*b,.81*c); p.C(.44*b,.81*c,.52*b,.75*c,.52*b,.67*c)
    p.C(.52*b,.59*c,.45*b,.51*c,.35*b,.51*c); p.C(.27*b,.51*c,.19*b,.58*c,.19*b,.67*c)
    p.C(.19*b,.74*c,.27*b,.82*c,.36*b,.81*c); p.Z(); p.M(.21*b,.98*c); p.L(.22*b,.89*c)
    p.L(.16*b,.85*c); p.L(.08*b,.88*c); p.L(.02*b,.79*c); p.L(.09*b,.74*c); p.L(.08*b,.67*c)
    p.L(0,.63*c); p.L(.03*b,.53*c); p.L(.12*b,.54*c); p.L(.16*b,.48*c); p.L(.13*b,.4*c)
    p.L(.22*b,.35*c); p.L(.28*b,.42*c); p.L(.36*b,.41*c); p.L(.39*b,.33*c); p.L(.5*b,.36*c)
    p.L(.49*b,.45*c); p.L(.55*b,.49*c); p.L(.63*b,.45*c); p.L(.69*b,.54*c); p.L(.62*b,.6*c)
    p.L(.63*b,.67*c); p.L(.71*b,.7*c); p.L(.68*b,.8*c); p.L(.59*b,.79*c); p.L(.55*b,.85*c)
    p.L(.59*b,.79*c); p.L(.55*b,.85*c); p.L(.59*b,.93*c); p.L(.49*b,.98*c); p.L(.43*b,.91*c)
    p.L(.36*b,.92*c); p.L(.32*b,c); p.L(.21*b,.98*c); p.Z(); p.fs()

def _ic_event(p, b, c):
    p.begin(); p.M(b-.5*c,0); p.A(.5*c,.5*c,0,0,1,b-.5*c,c); p.L(0,c); p.L(.5*c,.5*c); p.L(0,0)
    p.Z(); p.fs()

def _ic_event2(p, b, c):
    p.begin(); p.M(b-.5*c,0); p.A(.5*c,.5*c,0,0,1,b-.5*c,c); p.L(0,c); p.A(.5*c,.5*c,0,0,0,0,0)
    p.Z(); p.fs()

def _ic_comm_netw(p, b, c):
    p.begin(); p.M(.2*b,c); p.L(0,.5*c); p.L(.2*b,0); p.M(.8*b,c); p.L(b,.5*c); p.L(.8*b,0)
    p.M(0,.5*c); p.L(b,.5*c); p.s()

def _ic_contract_small(p, b, c):
    p.begin(); p.M(0,0); p.L(b,0); p.L(b,c); p.L(0,c); p.Z(); p.M(0,.2*c); p.L(b,.2*c)
    p.M(0,.8*c); p.L(b,.8*c); p.fs()

def _ic_representation_small(p, b, c):
    p.begin(); p.M(0,0); p.L(b,0); p.L(b,.85*c); p.A(.35*b,.35*c,0,0,0,.5*b,.85*c)
    p.A(.35*b,.35*c,0,0,1,0,.85*c); p.Z(); p.M(0,.2*c); p.L(b,.2*c); p.fs()

def _ic_product_small(p, b, c):
    p.begin(); p.M(0,0); p.L(b,0); p.L(b,c); p.L(0,c); p.Z(); p.M(0,.2*c); p.L(.5*b,.2*c)
    p.L(.5*b,0); p.fs()

def _ic_location_fg(p, b, c):  # the pin inside the full location shape (outline only)
    p.dash(False); p.tr(3,0); b -= 6; p.begin(); p.M(.5*b,c); p.A(.1775*b,.3*c,0,0,0,.345*b,.7*c)
    p.A(.538*b,.364*c,0,0,1,.5*b,0); p.A(.538*b,.364*c,0,0,1,.655*b,.7*c)
    p.A(.1775*b,.3*c,0,0,0,.5*b,c); p.s()

def _ic_node(p, b, c):
    p.begin(); p.M(0,.25*c); p.L(.25*b,0); p.L(b,0); p.L(b,.75*c); p.L(.75*b,c); p.L(0,c); p.Z()
    p.M(0,.25*c); p.L(.75*b,.25*c); p.L(.75*b,c); p.M(b,0); p.L(.75*b,.25*c); p.fs()

def _ic_network(p, b, c):
    p.tr(0,2); c -= 4; p.begin(); p.M(.4*b,.2*c); p.L(.85*b,.2*c); p.L(.6*b,.8*c); p.L(.15*b,.8*c)
    p.Z(); p.s()
    p.ink(); p.E(.25*b,0,.3*b,.4*c); p.f()
    p.E(.7*b,0,.3*b,.4*c); p.f()
    p.E(0,.6*c,.3*b,.4*c); p.f()
    p.E(.45*b,.6*c,.3*b,.4*c); p.f()

def _ic_actor(p, b, c):
    p.E(.2*b,0,.6*b,.3*c); p.fs()
    p.begin(); p.M(.5*b,.3*c); p.L(.5*b,.75*c); p.M(0,.45*c); p.L(b,.45*c); p.M(0,c)
    p.L(.5*b,.75*c); p.L(b,c); p.s()

def _ic_role(p, b, c):
    p.begin(); p.M(.8*b,0); p.L(.2*b,0); p.A(.2*b,.5*c,0,0,0,.2*b,c); p.L(.8*b,c); p.fs()
    p.E(.6*b,0,.4*b,c); p.fs()

def _ic_passive(p, b, c):
    p.begin(); p.M(0,0); p.L(b,0); p.L(b,c); p.L(0,c); p.Z(); p.M(0,.2*c); p.L(b,.2*c); p.fs()

def _ic_plateau(p, b, c):
    p.ink(); p.R(.4*b,0,.6*b,.2*c); p.f()
    p.R(.2*b,.4*c,.6*b,.2*c); p.f()
    p.R(0,.8*c,.6*b,.2*c); p.f()

def _ic_product(p, b, c):
    p.begin(); p.M(0,0); p.L(b,0); p.L(b,c); p.L(0,c); p.Z(); p.M(0,.2*c); p.L(.5*b,.2*c)
    p.L(.5*b,0); p.fs()

def _ic_contract(p, b, c):
    p.begin(); p.M(0,0); p.L(b,0); p.L(b,c); p.L(0,c); p.Z(); p.M(0,.2*c); p.L(b,.2*c)
    p.M(0,.8*c); p.L(b,.8*c); p.fs()

def _ic_process(p, b, c):
    p.begin(); p.M(0,.3*c); p.L(.6*b,.3*c); p.L(.6*b,0); p.L(b,.5*c); p.L(.6*b,c); p.L(.6*b,.7*c)
    p.L(0,.7*c); p.Z(); p.fs()

def _ic_deliverable(p, b, c):
    p.begin(); p.M(0,0); p.L(b,0); p.L(b,.85*c); p.A(.35*b,.35*c,0,0,0,.5*b,.85*c)
    p.A(.35*b,.35*c,0,0,1,0,.85*c); p.Z(); p.fs()

def _ic_device(p, b, c):
    p.RR(0,0,b,.88*c,.1*b,.1*c); p.fs()
    p.begin(); p.M(.1*b,.88*c); p.L(0,c); p.L(b,c); p.L(.9*b,.88*c); p.fs()

def _ic_driver(p, b, c):
    p.begin(); p.M(0,.5*c); p.L(b,.5*c); p.M(.5*b,0); p.L(.5*b,c); p.M(.145*b,.145*c)
    p.L(.855*b,.855*c); p.M(.145*b,.855*c); p.L(.855*b,.145*c); p.s()
    p.ink(); p.E(.35*b,.35*c,.3*b,.3*c); p.fs()
    p.sw(2, True); p.E(.1*b,.1*c,.8*b,.8*c); p.s()

def _ic_assessment(p, b, c):
    p.E(.2*b,0,.8*b,.8*c); p.fs()
    p.begin(); p.M(0,c); p.L(.32*b,.68*c); p.s()

def _ic_goal(p, b, c):
    p.E(0,0,b,c); p.fs()
    p.E(.15*b,.15*c,.7*b,.7*c); p.s()
    p.ink(); p.E(.3*b,.3*c,.4*b,.4*c); p.fs()

def _ic_grouping(p, b, c):
    p.begin(); p.M(0,.3*c); p.L(b,.3*c); p.L(b,c); p.L(0,c); p.Z(); p.M(0,.3*c); p.L(0,0)
    p.L(.75*b,0); p.L(.75*b,.3*c); p.fs()

def _ic_outcome(p, b, c):
    p.E(0,.2*b,.8*b,.8*c); p.fs()
    p.E(.15*b,.35*b,.5*b,.5*c); p.s()
    p.E(.3*b,.5*b,.2*b,.2*c); p.s()
    p.sw(3); p.cap(); p.begin(); p.M(.4*b,.6*c); p.L(.9*b,.1*c); p.M(.42*b,.4*c); p.L(.4*b,.6*c)
    p.L(.6*b,.58*c); p.M(.8*b,0); p.L(.75*b,.25*c); p.L(b,.2*c); p.s()

def _ic_principle(p, b, c):
    p.begin(); p.M(.05*b,.05*c); p.A(2.3*b,2.3*c,0,0,1,.95*b,.05*c)
    p.A(2.3*b,2.3*c,0,0,1,.95*b,.95*c); p.A(2.3*b,2.3*c,0,0,1,.05*b,.95*c)
    p.A(2.3*b,2.3*c,0,0,1,.05*b,.05*c); p.Z(); p.fs()
    p.ink(); p.begin(); p.M(.45*b,.7*c); p.L(.42*b,.15*c); p.L(.58*b,.15*c); p.L(.55*b,.7*c)
    p.Z(); p.f()
    p.R(.45*b,.75*c,.1*b,.1*c); p.f()

def _ic_representation(p, b, c):  # the line sits 15 px from the top, whatever the height
    p.begin(); p.M(0,0); p.L(b,0); p.L(b,.85*c); p.A(.35*b,.35*c,0,0,0,.5*b,.85*c)
    p.A(.35*b,.35*c,0,0,1,0,.85*c); p.Z(); p.fs()
    p.begin(); p.M(0,15); p.L(b,15); p.s()

def _ic_requirement(p, b, c):
    p.begin(); p.M(.25*b,0); p.L(b,0); p.L(.75*b,c); p.L(0,c); p.Z(); p.fs()

def _ic_constraint(p, b, c):
    p.begin(); p.M(.25*b,0); p.L(b,0); p.L(.75*b,c); p.L(0,c); p.Z(); p.M(.45*b,0); p.L(.2*b,c)
    p.fs()

def _ic_material(p, b, c):
    p.begin(); p.M(0,.5*c); p.L(.25*b,0); p.L(.75*b,0); p.L(b,.5*c); p.L(.75*b,c); p.L(.25*b,c)
    p.Z(); p.M(.15*b,.5*c); p.L(.31*b,.2*c); p.M(.69*b,.2*c); p.L(.85*b,.5*c); p.M(.68*b,.8*c)
    p.L(.32*b,.8*c); p.fs()

def _ic_distribution(p, b, c):
    p.begin(); p.M(.1*b,.25*c); p.L(.9*b,.25*c); p.L(b,.5*c); p.L(.9*b,.75*c); p.L(.1*b,.75*c)
    p.L(0,.5*c); p.fs()
    p.begin(); p.M(.2*b,0); p.L(0,.5*c); p.L(.2*b,c); p.M(.8*b,0); p.L(b,.5*c); p.L(.8*b,c); p.s()

def _ic_resource(p, b, c):
    p.begin(); p.M(.51*b,.34*c); p.L(.51*b,.65*c); p.M(.35*b,.34*c); p.L(.35*b,.65*c)
    p.M(.19*b,.34*c); p.L(.19*b,.65*c); p.M(.91*b,.4*c); p.C(.93*b,.39*c,.95*b,.39*c,.97*b,.4*c)
    p.C(.99*b,.4*c,b,.41*c,b,.43*c); p.C(b,.48*c,b,.52*c,b,.57*c)
    p.C(b,.58*c,.99*b,.59*c,.98*b,.6*c); p.C(.96*b,.6*c,.93*b,.6*c,.91*b,.6*c); p.M(0,.73*c)
    p.C(0,.6*c,0,.43*c,0,.27*c); p.C(0,.24*c,.03*b,.21*c,.08*b,.21*c)
    p.C(.33*b,.2*c,.61*b,.2*c,.84*b,.21*c); p.C(.88*b,.22*c,.89*b,.24*c,.9*b,.26*c)
    p.C(.91*b,.41*c,.91*b,.57*c,.9*b,.72*c); p.C(.9*b,.74*c,.88*b,.78*c,.83*b,.79*c)
    p.C(.57*b,.79*c,.32*b,.79*c,.06*b,.79*c); p.C(.02*b,.78*c,0,.76*c,0,.73*c); p.Z(); p.fs()

def _ic_capability(p, b, c):
    p.begin(); p.M(b,0); p.L(b,c); p.L(0,c); p.L(0,.67*c); p.L(.33*b,.67*c); p.L(.33*b,.33*c)
    p.L(.67*b,.33*c); p.L(.67*b,0); p.Z(); p.M(.67*b,.33*c); p.L(b,.33*c); p.M(.33*b,.67*c)
    p.L(b,.67*c); p.M(.33*b,.67*c); p.L(.33*b,c); p.M(.67*b,.33*c); p.L(.67*b,c); p.fs()

def _ic_course(p, b, c):
    p.E(.4*b,0,.6*b,.6*c); p.fs()
    p.E(.5*b,.1*c,.4*b,.4*c); p.s()
    p.sw(3); p.cap(); p.begin(); p.M(0,c); p.A(.7*b,.7*c,0,0,1,.41*b,.56*c); p.M(.14*b,.54*c)
    p.L(.41*b,.56*c); p.L(.3*b,.78*c); p.s()
    p.ink(); p.E(.6*b,.2*c,.2*b,.2*c); p.f()

def _ic_value_stream(p, b, c):
    p.begin(); p.M(0,0); p.L(.75*b,0); p.L(b,.5*c); p.L(.75*b,c); p.L(0*b,c); p.L(.25*b,.5*c)
    p.Z(); p.fs()

def _ic_work_package(p, b, c):
    p.begin(); p.M(.733*b,.7765*c); p.L(.3308*b,.7765*c)
    p.C(.1856*b,.7765*c,.034*b,.6281*c,.034*b,.3939*c)
    p.C(.0314*b,.2015*c,.1742*b,.0381*c,.3308*b,.0381*c)
    p.C(.5106*b,.0381*c,.6267*b,.2026*c,.6267*b,.3939*c)
    p.C(.6267*b,.4924*c,.5785*b,.603*c,.4776*b,.6743*c); p.s()
    p.ink(); p.begin(); p.M(.7247*b,.908*c); p.L(.7247*b,.6418*c); p.L(.9147*b,.7749*c); p.Z()
    p.fs()

def _ic_artifact(p, b, c):
    p.begin(); p.M(0,0); p.L(.7*b,0); p.L(b,.22*c); p.L(b,c); p.L(0,c); p.Z(); p.fs()
    p.begin(); p.M(.7*b,0); p.L(.7*b,.22*c); p.L(b,.22*c); p.s()

def _ic_system_software(p, b, c):
    p.E(.3*b,0,.7*b,.7*c); p.fs()
    p.E(0,.02*c,.98*b,.98*c); p.fs()

def _ic_path(p, b, c):
    p.begin(); p.M(.2*b,c); p.L(0,.5*c); p.L(.2*b,0); p.M(.8*b,c); p.L(b,.5*c); p.L(.8*b,0); p.s()
    p.dash(True); p.begin(); p.M(0,.5*c); p.L(b,.5*c); p.s()


# Harvested from draw.io's own SVG export (specimen made by gen_templates.py); do not edit by hand.
# _ICONS: appType -> primitives (tag, data, fill, stroke-width, dash, cap[, fixed]) in px relative to the
# cell's top-right corner. A trailing True marks a width draw.io sets itself (setStrokeWidth(n)): it
# does not follow the cell's strokeWidth; the others scale with it (checked by exporting at 1 and 3). fill: f = the box fill, i = the line colour, n = none; width 0 = no outline.
_ICONS = {
    'actor': (
        ('e', '-12.5 7.25 2.7 2.25', 'f', 1.0, '', ''),
        ('p', 'M-12.5 9.5 L-12.5 16.25 M-17 11.75 L-8 11.75 M-17 20 L-12.5 16.25 L-8 20', 'n', 1.0, '', ''),
    ),
    'amValue': (
        ('e', '-12.5 12.5 7.5 4.5', 'f', 1.0, '', ''),
    ),
    'artifact': (
        ('p', 'M-18 5 L-10.3 5 L-7 8.3 L-7 20 L-18 20 ZM-10.3 5 L-10.3 8.3 L-7 8.3', 'n', 1.0, '', ''),
    ),
    'assess': (
        ('e', '-11 11 6 6', 'f', 1.0, '', ''),
        ('p', 'M-20 20 L-15.2 15.2', 'n', 1.0, '', ''),
    ),
    'capability': (
        ('p', 'M-5 5 L-5 20 L-20 20 L-20 15.05 L-15.05 15.05 L-15.05 9.95 L-9.95 9.95 L-9.95 5 ZM-9.95 9.95 L-5 9.95 M-15.05 15.05 L-5 15.05 M-15.05 15.05 L-15.05 20 M-9.95 9.95 L-9.95 20', 'f', 1.0, '', ''),
    ),
    'collab': (
        ('e', '-15.5 12.5 4.5 4.5', 'f', 1.0, '', ''),
        ('e', '-9.5 12.5 4.5 4.5', 'f', 1.0, '', ''),
    ),
    'commPath': (
        ('p', 'M-18.5 10 L-20 12.5 L-18.5 15 M-6.5 10 L-5 12.5 L-6.5 15', 'n', 1.0, '', ''),
        ('p', 'M-20 12.5 L-5 12.5', 'n', 1.0, '3 3', ''),
    ),
    'comp': (
        ('p', 'M-15.75 5 L-6 5 L-6 20 L-15.75 20 Z', 'f', 1.0, '', ''),
        ('p', 'M-19 8.75 L-12.5 8.75 L-12.5 11 L-19 11 Z', 'f', 1.0, '', ''),
        ('p', 'M-19 14 L-12.5 14 L-12.5 16.25 L-19 16.25 Z', 'f', 1.0, '', ''),
    ),
    'constraint': (
        ('p', 'M-16.25 9 L-5 9 L-8.75 16 L-20 16 ZM-13.25 9 L-17 16', 'f', 1.0, '', ''),
    ),
    'contract': (
        ('p', 'M-20 8 L-5 8 L-5 17 L-20 17 ZM-20 9.8 L-5 9.8 M-20 15.2 L-5 15.2', 'f', 1.0, '', ''),
    ),
    'course': (
        ('e', '-9.5 9.5 4.5 4.5', 'f', 1.0, '', ''),
        ('e', '-9.5 9.5 3 3', 'n', 1.0, '', ''),
        ('p', 'M-20 20 C-19.05 16.99 -16.79 14.56 -13.85 13.4 M-17.9 13.1 L-13.85 13.4 L-15.5 16.7', 'n', 3.0, '', 'c', True),
        ('e', '-9.5 9.5 1.5 1.5', 'i', 0.0, '', '', True),
    ),
    'deliverable': (
        ('p', 'M-20 7 L-5 7 L-5 16.35 C-5.99 15.61 -7.34 15.19 -8.75 15.19 C-10.16 15.19 -11.51 15.61 -12.5 16.35 C-13.49 17.09 -14.84 17.51 -16.25 17.51 C-17.66 17.51 -19.01 17.09 -20 16.35 Z', 'f', 1.0, '', ''),
    ),
    'device': (
        ('p', 'M-18.5 5 L-6.5 5 A1.5 1.5 0 0 1 -5 6.5 L-5 16.7 A1.5 1.5 0 0 1 -6.5 18.2 L-18.5 18.2 A1.5 1.5 0 0 1 -20 16.7 L-20 6.5 A1.5 1.5 0 0 1 -18.5 5 Z', 'f', 1.0, '', ''),
        ('p', 'M-18.5 18.2 L-20 20 L-5 20 L-6.5 18.2', 'f', 1.0, '', ''),
    ),
    'distribution': (
        ('p', 'M-18.5 10.75 L-6.5 10.75 L-5 12.5 L-6.5 14.25 L-18.5 14.25 L-20 12.5', 'f', 1.0, '', ''),
        ('p', 'M-17 9 L-20 12.5 L-17 16 M-8 9 L-5 12.5 L-8 16', 'n', 1.0, '', ''),
    ),
    'driver': (
        ('p', 'M-20 12.5 L-5 12.5 M-12.5 5 L-12.5 20 M-17.83 7.17 L-7.17 17.83 M-17.83 17.83 L-7.17 7.17', 'n', 1.0, '', ''),
        ('e', '-12.5 12.5 2.25 2.25', 'i', 1.0, '', ''),
        ('e', '-12.5 12.5 6 6', 'n', 2.0, '', '', True),
    ),
    'equipment': (
        ('p', 'M-9.2 10.7 C-8.3 10.7 -7.25 10.1 -7.25 8.9 C-7.25 7.7 -8.3 7.1 -9.05 7.1 C-10.4 7.1 -11.15 8 -11.15 8.9 C-11.15 9.95 -10.25 10.7 -9.2 10.7 ZM-9.8 12.8 L-9.95 11.75 L-10.85 11.45 L-11.6 12.2 L-12.5 11.3 L-11.9 10.4 L-12.2 9.65 L-13.25 9.65 L-13.25 8.3 L-12.2 8.15 L-11.9 7.4 L-12.5 6.65 L-11.6 5.75 L-10.7 6.35 L-9.95 6.05 L-9.8 5 L-8.45 5 L-8.3 6.05 L-7.55 6.35 L-6.65 5.75 L-5.75 6.65 L-6.35 7.4 L-6.05 8.15 L-5 8.3 L-5 9.65 L-6.05 9.65 L-6.35 10.4 L-5.75 11.15 L-6.65 12.05 L-7.55 11.45 L-8.3 11.75 L-8.45 12.8 L-9.8 12.8 ZM-14.6 17.15 C-13.4 17.15 -12.2 16.25 -12.2 15.05 C-12.2 13.85 -13.25 12.65 -14.75 12.65 C-15.95 12.65 -17.15 13.7 -17.15 15.05 C-17.15 16.1 -15.95 17.3 -14.6 17.15 ZM-16.85 19.7 L-16.7 18.35 L-17.6 17.75 L-18.8 18.2 L-19.7 16.85 L-18.65 16.1 L-18.8 15.05 L-20 14.45 L-19.55 12.95 L-18.2 13.1 L-17.6 12.2 L-18.05 11 L-16.7 10.25 L-15.8 11.3 L-14.6 11.15 L-14.15 9.95 L-12.5 10.4 L-12.65 11.75 L-11.75 12.35 L-10.55 11.75 L-9.65 13.1 L-10.7 14 L-10.55 15.05 L-9.35 15.5 L-9.8 17 L-11.15 16.85 L-11.75 17.75 L-11.15 16.85 L-11.75 17.75 L-11.15 18.95 L-12.65 19.7 L-13.55 18.65 L-14.6 18.8 L-15.2 20 L-16.85 19.7 Z', 'f', 1.0, '', ''),
    ),
    'event': (
        ('p', 'M-9.5 8 C-7.01 8 -5 10.01 -5 12.5 C-5 14.99 -7.01 17 -9.5 17 L-20 17 L-15.5 12.5 L-20 8 Z', 'f', 1.0, '', ''),
    ),
    'event2': (
        ('p', 'M-9.5 8 C-7.01 8 -5 10.01 -5 12.5 C-5 14.99 -7.01 17 -9.5 17 L-20 17 C-17.51 17 -15.5 14.99 -15.5 12.5 C-15.5 10.01 -17.51 8 -20 8 Z', 'f', 1.0, '', ''),
    ),
    'facility': (
        ('p', 'M-20 20 L-20 5 L-18.05 5 L-18.05 15.5 L-13.7 13.25 L-13.7 15.5 L-9.35 13.25 L-9.35 15.5 L-5 13.25 L-5 20 Z', 'f', 1.0, '', ''),
    ),
    'func': (
        ('p', 'M-12.5 5 L-5 8 L-5 20 L-12.5 17 L-20 20 L-20 8 Z', 'f', 1.0, '', ''),
    ),
    'gap': (
        ('e', '-12.5 12.5 5.25 5.5', 'f', 1.0, '', ''),
        ('p', 'M-20 10.85 L-5 10.85 M-20 14.15 L-5 14.15', 'n', 1.0, '', ''),
    ),
    'generic': (
    ),
    'goal': (
        ('e', '-12.5 12.5 7.5 7.5', 'f', 1.0, '', ''),
        ('e', '-12.5 12.5 5.25 5.25', 'n', 1.0, '', ''),
        ('e', '-12.5 12.5 3 3', 'i', 1.0, '', ''),
    ),
    'grouping': (
        ('p', 'M-20 10.3 L-5 10.3 L-5 18 L-20 18 ZM-20 10.3 L-20 7 L-8.75 7 L-8.75 10.3', 'f', 1.0, '3 3', ''),
    ),
    'interaction': (
        ('p', 'M-11.75 5 C-8.02 5 -5 8.36 -5 12.5 C-5 16.64 -8.02 20 -11.75 20 ZM-13.25 5 C-16.98 5 -20 8.36 -20 12.5 C-20 16.64 -16.98 20 -13.25 20 Z', 'f', 1.0, '', ''),
    ),
    'interface': (
        ('e', '-8.75 12.5 3.75 3.5', 'f', 1.0, '', ''),
        ('p', 'M-20 12.5 L-12.5 12.5', 'n', 1.0, '', ''),
    ),
    'interface2': (
        ('p', 'M-20 12.5 L-11 12.5 M-5 6 C-8.31 6 -11 8.91 -11 12.5 C-11 16.09 -8.31 19 -5 19', 'n', 1.0, '', ''),
    ),
    'location': (
        ('p', 'M-12.5 5 C-14.44 5 -17 6.51 -17 9.5 C-17 11.11 -16.3 12.17 -15.63 13.23 C-14.39 15.18 -13.15 16.99 -12.5 20 C-11.85 16.99 -10.61 15.18 -9.37 13.23 C-8.7 12.17 -8 11.11 -8 9.5 C-8 6.51 -10.56 5 -12.5 5 Z', 'f', 1.0, '', ''),
    ),
    'material': (
        ('p', 'M-20 12.5 L-16.25 6 L-8.75 6 L-5 12.5 L-8.75 19 L-16.25 19 ZM-17.75 12.5 L-15.35 8.6 M-9.65 8.6 L-7.25 12.5 M-9.8 16.4 L-15.2 16.4', 'f', 1.0, '', ''),
    ),
    'meaning': (
        ('p', 'M-17.99 12.7 C-18.54 12.92 -19.16 12.72 -19.52 12.21 C-19.87 11.7 -19.87 11 -19.52 10.5 C-19.16 9.99 -18.54 9.79 -17.99 10.01 C-18 9.11 -17.49 8.31 -16.71 7.99 C-15.93 7.67 -15.06 7.9 -14.51 8.58 C-14.16 7.62 -13.3 7 -12.35 7 C-11.4 7 -10.55 7.62 -10.19 8.58 C-9.63 8.03 -8.83 7.87 -8.12 8.18 C-7.42 8.48 -6.93 9.19 -6.88 10.01 C-6.32 9.79 -5.7 9.99 -5.35 10.5 C-5 11 -5 11.7 -5.35 12.21 C-5.7 12.72 -6.32 12.92 -6.88 12.7 C-6.94 13.56 -7.47 14.3 -8.23 14.58 C-8.99 14.85 -9.83 14.6 -10.36 13.95 C-10.78 14.71 -11.54 15.17 -12.35 15.17 C-13.17 15.17 -13.92 14.71 -14.34 13.95 C-14.74 14.82 -15.89 15.25 -16.89 14.9 C-17.9 14.55 -18.39 13.57 -17.99 12.7 Z', 'f', 1.0, '', ''),
        ('p', 'M-20 7 L-20 7 L-20 7 L-20 7 Z', 'n', 1.0, '', ''),
        ('e', '-17.49 15.74 1 0.48', 'f', 1.0, '', ''),
        ('e', '-18.66 16.91 0.63 0.32', 'f', 1.0, '', ''),
        ('e', '-19.6 17.77 0.4 0.23', 'f', 1.0, '', ''),
    ),
    'netw': (
        ('p', 'M-14 9.2 L-7.25 9.2 L-11 15.8 L-17.75 15.8 Z', 'n', 1.0, '', ''),
        ('e', '-14 9.2 2.25 2.2', 'i', 0.0, '', '', True),
        ('e', '-7.25 9.2 2.25 2.2', 'i', 0.0, '', '', True),
        ('e', '-17.75 15.8 2.25 2.2', 'i', 0.0, '', '', True),
        ('e', '-11 15.8 2.25 2.2', 'i', 0.0, '', '', True),
    ),
    'node': (
        ('p', 'M-20 8.75 L-16.25 5 L-5 5 L-5 16.25 L-8.75 20 L-20 20 ZM-20 8.75 L-8.75 8.75 L-8.75 20 M-5 5 L-8.75 8.75', 'f', 1.0, '', ''),
    ),
    'outcome': (
        ('e', '-14 14 6 6', 'f', 1.0, '', ''),
        ('e', '-14 14 3.75 3.75', 'n', 1.0, '', ''),
        ('e', '-14 14 1.5 1.5', 'n', 1.0, '', ''),
        ('p', 'M-14 14 L-6.5 6.5 M-13.7 11 L-14 14 L-11 13.7 M-8 5 L-8.75 8.75 L-5 8', 'n', 3.0, '', 'c', True),
    ),
    'passive': (
        ('p', 'M-20 8 L-5 8 L-5 17 L-20 17 ZM-20 9.8 L-5 9.8', 'f', 1.0, '', ''),
    ),
    'path': (
        ('p', 'M-17 15 L-20 12.5 L-17 10 M-8 15 L-5 12.5 L-8 10', 'n', 1.0, '', ''),
        ('p', 'M-20 12.5 L-5 12.5', 'n', 1.0, '3 3', ''),
    ),
    'plateau': (
        ('p', 'M-14 7 L-5 7 L-5 9.2 L-14 9.2 Z', 'i', 0.0, '', '', True),
        ('p', 'M-17 11.4 L-8 11.4 L-8 13.6 L-17 13.6 Z', 'i', 0.0, '', '', True),
        ('p', 'M-20 15.8 L-11 15.8 L-11 18 L-20 18 Z', 'i', 0.0, '', '', True),
    ),
    'principle': (
        ('p', 'M-19.25 5.75 C-14.79 4.86 -10.21 4.86 -5.75 5.75 C-4.86 10.21 -4.86 14.79 -5.75 19.25 C-10.21 20.14 -14.79 20.14 -19.25 19.25 C-20.14 14.79 -20.14 10.21 -19.25 5.75 Z', 'f', 1.0, '', ''),
        ('p', 'M-13.25 15.5 L-13.7 7.25 L-11.3 7.25 L-11.75 15.5 Z', 'i', 0.0, '', '', True),
        ('p', 'M-13.25 16.25 L-11.75 16.25 L-11.75 17.75 L-13.25 17.75 Z', 'i', 0.0, '', '', True),
    ),
    'proc': (
        ('p', 'M-20 10.7 L-11 10.7 L-11 8 L-5 12.5 L-11 17 L-11 14.3 L-20 14.3 Z', 'f', 1.0, '', ''),
    ),
    'product': (
        ('p', 'M-20 8 L-5 8 L-5 17 L-20 17 ZM-20 9.8 L-12.5 9.8 L-12.5 8', 'f', 1.0, '', ''),
    ),
    'representation': (
        ('p', 'M-20 8 L-5 8 L-5 15.65 C-5.99 15.05 -7.34 14.7 -8.75 14.7 C-10.16 14.7 -11.51 15.05 -12.5 15.65 C-13.49 16.25 -14.84 16.6 -16.25 16.6 C-17.66 16.6 -19.01 16.25 -20 15.65 ZM-20 9.8 L-5 9.8', 'f', 1.0, '', ''),
    ),
    'requirement': (
        ('p', 'M-16.25 9 L-5 9 L-8.75 16 L-20 16 Z', 'f', 1.0, '', ''),
    ),
    'resource': (
        ('p', 'M-12.35 10.42 L-12.35 14.45 M-14.75 10.42 L-14.75 14.45 M-17.15 10.42 L-17.15 14.45 M-6.35 11.2 C-6.05 11.07 -5.75 11.07 -5.45 11.2 C-5.15 11.2 -5 11.33 -5 11.59 C-5 12.24 -5 12.76 -5 13.41 C-5 13.54 -5.15 13.67 -5.3 13.8 C-5.6 13.8 -6.05 13.8 -6.35 13.8 M-20 15.49 C-20 13.8 -20 11.59 -20 9.51 C-20 9.12 -19.55 8.73 -18.8 8.73 C-15.05 8.6 -10.85 8.6 -7.4 8.73 C-6.8 8.86 -6.65 9.12 -6.5 9.38 C-6.35 11.33 -6.35 13.41 -6.5 15.36 C-6.5 15.62 -6.8 16.14 -7.55 16.27 C-11.45 16.27 -15.2 16.27 -19.1 16.27 C-19.7 16.14 -20 15.88 -20 15.49 Z', 'f', 1.0, '', ''),
    ),
    'role': (
        ('p', 'M-8 8 L-17 8 C-18.66 8 -20 10.01 -20 12.5 C-20 14.99 -18.66 17 -17 17 L-8 17', 'f', 1.0, '', ''),
        ('e', '-8 12.5 3 4.5', 'f', 1.0, '', ''),
    ),
    'serv': (
        ('p', 'M-9.5 8 C-7.01 8 -5 10.01 -5 12.5 C-5 14.99 -7.01 17 -9.5 17 L-15.5 17 C-17.99 17 -20 14.99 -20 12.5 C-20 10.01 -17.99 8 -15.5 8 Z', 'f', 1.0, '', ''),
    ),
    'sysSw': (
        ('e', '-10.25 10.25 5.25 5.25', 'f', 1.0, '', ''),
        ('e', '-12.65 12.65 7.35 7.35', 'f', 1.0, '', ''),
    ),
    'valueStream': (
        ('p', 'M-20 7 L-8.75 7 L-5 12.5 L-8.75 18 L-20 18 L-16.25 12.5 Z', 'f', 1.0, '', ''),
    ),
    'workPackage': (
        ('p', 'M-9 16.09 L-15.04 16.09 C-17.22 16.09 -19.49 14.17 -19.49 11.12 C-19.53 8.62 -17.39 6.5 -15.04 6.5 C-12.34 6.5 -10.6 8.63 -10.6 11.12 C-10.6 12.4 -11.32 13.84 -12.84 14.77', 'n', 1.0, '', ''),
        ('p', 'M-9.13 17.8 L-9.13 14.34 L-6.28 16.07 Z', 'i', 1.0, '', ''),
    ),
}


_MEANING = (  # (tag, numbers as fractions of width/height): harvested by tools/gen_meaning.py
    ('p', 'M 0.13383 0.51791 C 0.09706 0.53802 0.05567 0.52007 0.03219 0.47380 C 0.00869 0.42753 0.00869 0.36400 0.03219 0.31773 C 0.05567 0.27147 0.09706 0.25351 0.13383 0.27362 C 0.13354 0.19216 0.16760 0.11896 0.21931 0.08996 C 0.27101 0.06096 0.32951 0.08222 0.36611 0.14333 C 0.38961 0.05673 0.44657 -0.00007 0.50990 -0.00007 C 0.57323 -0.00007 0.63019 0.05673 0.65369 0.14333 C 0.69127 0.09342 0.74487 0.07936 0.79186 0.10702 C 0.83884 0.13471 0.87106 0.19931 0.87490 0.27362 C 0.91169 0.25351 0.95306 0.27147 0.97656 0.31773 C 1.00006 0.36400 1.00006 0.42753 0.97656 0.47380 C 0.95306 0.52007 0.91169 0.53802 0.87490 0.51791 C 0.87090 0.59647 0.83526 0.66378 0.78451 0.68869 C 0.73377 0.71360 0.67784 0.69122 0.64263 0.63191 C 0.61463 0.70053 0.56426 0.74249 0.50990 0.74249 C 0.45554 0.74249 0.40517 0.70053 0.37717 0.63191 C 0.35044 0.71107 0.27431 0.74973 0.20711 0.71824 C 0.13991 0.68676 0.10711 0.59707 0.13383 0.51791 Z'),
    ('e', '0.16701 0.79478 0.06637 0.04398'),
    ('e', '0.08959 0.90064 0.04203 0.02931'),
    ('e', '0.02654 0.97882 0.02654 0.02118'),
)


# draw.io's stand-alone full-size ArchiMate 3 shapes: shape=mxgraph.archimate3.<name>
_FULL = {
    "service": _ic_service, "process": _ic_process, "event": _ic_event, "event2": _ic_event2,
    "function": _ic_function, "interaction": _ic_interaction, "interface": _ic_interface,
    "collaboration": _ic_collaboration, "component": _ic_component, "actor": _ic_actor,
    "role": _ic_role, "node": _ic_node, "device": _ic_device, "artifact": _ic_artifact,
    "material": _ic_material, "passive": _ic_passive, "facility": _ic_facility,
    "equipment": _ic_equipment, "sysSw": _ic_system_software, "network": _ic_network,
    "commNetw": _ic_comm_netw, "path": _ic_path, "capability": _ic_capability,
    "valueStream": _ic_value_stream, "workPackage": _ic_work_package,
    "distribution": _ic_distribution, "resource": _ic_resource, "deliverable": _ic_deliverable,
    "plateau": _ic_plateau, "driver": _ic_driver, "assess": _ic_assessment, "goal": _ic_goal,
    "outcome": _ic_outcome, "principle": _ic_principle, "requirement": _ic_requirement,
    "constraint": _ic_constraint, "course": _ic_course, "locationIcon": _ic_location,
    "gapIcon": _ic_gap, "grouping": _ic_grouping, "representation": _ic_representation,
    "contractSmall": _ic_contract_small, "representationSmall": _ic_representation_small,
    "productSmall": _ic_product_small}
_TECH_ICON = {"sysSw": _ic_system_software, "device": _ic_device, "facility": _ic_facility,
              "equipment": _ic_equipment, "plateau": _ic_plateau}




class _ArchimateBrush(object):
    """Paints draw.io's ArchiMate 3 stencils (``mxgraph.archimate3.*``) as SVG fragments. The
    icon routines are ports of draw.io's own shape code (mxArchiMate3, Apache-2.0); the methods
    build presentation-attribute markup into ``self.out``, which the page parses back into elements."""

    def __init__(self, style, bare):
        self.out = []
        self.style, self.bare = style, bare

    def _paint(self, c, text=False):
        st = c.style
        dfill, dstroke = ("none", "none") if (text or "text" in c.bare) else ("#ffffff", "#000000")
        fill, fop = _am_colour(st.get("fillColor"), dfill)
        stroke, sop = _am_colour(st.get("strokeColor"), dstroke)
        if "fillColor" in st and st["fillColor"] == "default" and not text:
            fill = "#ffffff"
        sw = _flt(st.get("strokeWidth"), 1.0)
        return dict(fill=fill, stroke=stroke, sw=sw, fop=fop, sop=sop,
                    dash=self._dash(st, sw), alpha=_flt(st.get("opacity"), 100.0) / 100.0,
                    falpha=_flt(st.get("fillOpacity"), 100.0) / 100.0,
                    salpha=_flt(st.get("strokeOpacity"), 100.0) / 100.0)

    @staticmethod
    def _dash(st, sw):
        if st.get("dashed") != "1":
            return None
        pat = st.get("dashPattern", "3 3").replace(",", " ").split()
        k = 1.0 if st.get("fixDash") == "1" else sw
        vals = [max(1.0, _flt(x, 3.0)) * k for x in pat] or [3 * k, 3 * k]
        return ",".join(_n(v) for v in vals)

    def _a(self, pt, fill=True, stroke=True, fill_override=None):
        """Presentation attributes for a shape."""
        out = []
        if fill:
            f = fill_override or pt["fill"]
            out.append('fill="%s"' % f)
            fo = (pt["fop"] if pt["fop"] is not None else 1.0) * pt["falpha"] * pt["alpha"]
            if fo < 0.999 and f != "none":
                out.append('fill-opacity="%s"' % _n(fo))
        else:
            out.append('fill="none"')
        if stroke and pt["stroke"] != "none":
            out.append('stroke="%s" stroke-width="%s"' % (pt["stroke"], _n(pt["sw"])))
            so = (pt["sop"] if pt["sop"] is not None else 1.0) * pt["salpha"] * pt["alpha"]
            if so < 0.999:
                out.append('stroke-opacity="%s"' % _n(so))
            if pt["dash"]:
                out.append('stroke-dasharray="%s"' % pt["dash"])
        return " ".join(out)

    # -- drawing order: depth first, children right after their parent

    @staticmethod
    def _rect(x, y, w, h, st, a, rounded=None):
        r = ""
        if rounded is None:
            rounded = st.get("rounded") == "1"
        if rounded:
            if st.get("absoluteArcSize") == "1":
                rr = min(_flt(st.get("arcSize"), 20.0) / 2.0, w / 2.0, h / 2.0)
            else:
                rr = min(w, h) * _flt(st.get("arcSize"), 15.0) / 100.0
            r = ' rx="%s" ry="%s"' % (_n(rr), _n(rr))
        return '<rect x="%s" y="%s" width="%s" height="%s"%s %s/>' % (_n(x), _n(y), _n(w), _n(h), r, a)


    def _pen_shape(self, fn, x, y, w, h, pt, dx=0.0, dy=0.0, dashed=False, nofill=False):
        """Draw a ported draw.io icon routine into box (x,y,w,h): strokes follow the
        style (dashed, colour, none), and ink fills use the stroke colour."""
        pen = _Pen(dashed or bool(pt["dash"]))
        fn(pen, w, h)
        ink = pt["stroke"]
        # the ink parts of a stand-alone symbol are filled with the strokeColor, its own alpha
        # included (and fillOpacity / opacity, not strokeOpacity); with strokeColor=none they are black
        inkfill = ink if ink != "none" else "#000000"
        ink_fo = (pt["sop"] if (pt["sop"] is not None and ink != "none") else 1.0) * pt["falpha"] * pt["alpha"]
        fo = (pt["fop"] if pt["fop"] is not None else 1.0) * pt["falpha"] * pt["alpha"]
        so = (pt["sop"] if pt["sop"] is not None else 1.0) * pt["salpha"] * pt["alpha"]
        for pr in pen.prims:
            sw = pr["w"] if pr["fixed"] else pt["sw"] * pr["w"]
            inked = ink != "none"
            if pr["mode"] == "f":
                fill, stroked = (inkfill if pr["ink"] else pt["fill"]), False
                attrs = 'fill="%s" stroke="none"' % fill
            else:
                fill = "none" if (pr["mode"] == "s" or (nofill and not pr["ink"])) else (inkfill if pr["ink"] else pt["fill"])
                stroked = inked
                if not inked:
                    if fill == "none":
                        continue
                    attrs = 'fill="%s" stroke="none"' % fill
                else:
                    attrs = 'fill="%s" stroke="%s" stroke-width="%s"' % (fill, ink, _n(sw))
                    if pr["round"]:
                        attrs += ' stroke-linecap="round"'
                    if pr["dashed"]:
                        attrs += ' stroke-dasharray="%s"' % (pt["dash"] or "%s,%s" % (_n(3 * sw), _n(3 * sw)))
            # fill and stroke opacity (the colour's own alpha, fillOpacity / strokeOpacity, opacity)
            fo_ = ink_fo if (pr["ink"] and pr["mode"] != "s") else fo
            if fill != "none" and fo_ < 0.999:
                attrs += ' fill-opacity="%s"' % _n(max(fo_, 0.0))
            if stroked and so < 0.999:
                attrs += ' stroke-opacity="%s"' % _n(max(so, 0.0))
            self.out.append('<path transform="translate(%s %s)" d="%s" %s/>'
                            % (_n(x + dx), _n(y + dy), pr["d"], attrs))

    def _fractions(self, prims, x, y, w, h, pt):
        """Draw a harvested stencil whose numbers are fractions of the cell's width and height."""
        a = self._a(pt)
        for tag, data in prims:
            if tag == "e":
                cx, cy, rx, ry = [float(v) for v in data.split()]
                self.out.append('<ellipse cx="%s" cy="%s" rx="%s" ry="%s" %s/>' % (
                    _n(x + cx * w), _n(y + cy * h), _n(rx * w), _n(ry * h), a))
                continue
            toks, k, res = data.split(), 0, []
            for t in toks:
                if t.isalpha():
                    res.append(t)
                else:
                    res.append(_n(x + float(t) * w) if k % 2 == 0 else _n(y + float(t) * h))
                    k += 1
            self.out.append('<path d="%s" %s/>' % (" ".join(res), a))

    def _archimate_box(self, c, x, y, w, h, pt):
        st = c.style
        kind = st.get("archiType", "square")
        a = self._a(pt)
        if kind == "rounded":
            self.out.append('<rect x="%s" y="%s" width="%s" height="%s" rx="10" ry="10" %s/>'
                            % (_n(x), _n(y), _n(w), _n(h), a))
        elif kind == "oct" and w >= 20 and h >= 20:
            pts = [(0, 10), (10, 0), (w - 10, 0), (w, 10), (w, h - 10), (w - 10, h), (10, h), (0, h - 10)]
            self.out.append('<polygon points="%s" %s/>' % (
                " ".join("%s,%s" % (_n(x + px), _n(y + py)) for px, py in pts), a))
        else:
            self.out.append('<rect x="%s" y="%s" width="%s" height="%s" %s/>'
                            % (_n(x), _n(y), _n(w), _n(h), a))
        prims = _ICONS.get(st.get("appType", ""))
        if prims:
            self._template(prims, x + w, y, pt, scale_sw=True)

    def _template(self, prims, ox, oy, pt, scale_sw, rot=None, colour=None):
        """Place harvested draw.io primitives (coordinates relative to (ox, oy))."""
        ink = colour or pt["stroke"]  # "none" when strokeColor=none: then nothing of the icon is inked
        out = []
        for prim in prims:
            tag, data, fill, sw, dash, cap = prim[:6]
            fixed = len(prim) > 6 and prim[6]
            # draw.io fills "ink" shapes black when strokeColor=none, but draws no outlines then
            f = {"f": pt["fill"], "i": "#000000", "n": "none"}[fill]
            inked = sw != 0 and ink != "none"  # width 0: drawn with fill only
            if inked:
                width = pt["sw"] * sw if scale_sw and not fixed else sw
                at = 'fill="%s" stroke="%s" stroke-width="%s"' % (f, ink, _n(width))
            else:
                at = 'fill="%s" stroke="none"' % f
            fo = (pt.get("fop") if pt.get("fop") is not None else 1.0) * pt.get("falpha", 1.0) * pt["alpha"]
            so = (pt.get("sop") if pt.get("sop") is not None else 1.0) * pt.get("salpha", 1.0) * pt["alpha"]
            if fo < 0.999 and f != "none":
                at += ' fill-opacity="%s"' % _n(fo)
            if so < 0.999 and inked:
                at += ' stroke-opacity="%s"' % _n(so)
            if dash and inked:
                at += ' stroke-dasharray="%s"' % ",".join(_n(float(v) * (pt["sw"] if scale_sw else 1.0)) for v in dash.split())
            if cap and inked:
                at += ' stroke-linecap="round"'
            if tag == "e":
                cx, cy, rx, ry = [float(v) for v in data.split()]
                out.append('<ellipse cx="%s" cy="%s" rx="%s" ry="%s" %s/>' % (_n(cx), _n(cy), _n(rx), _n(ry), at))
            else:
                out.append('<path d="%s" %s/>' % (data, at))
        tr = "translate(%s %s)" % (_n(ox), _n(oy)) + (" rotate(%s)" % _n(rot) if rot is not None else "")
        self.out.append('<g transform="%s">%s</g>' % (tr, "".join(out)))

    def _tech_box(self, c, x, y, w, h, pt):
        a = self._a(pt)
        d = ("M%s %sL%s %sL%s %sL%s %sL%s %sL%s %sZM%s %sL%s %sL%s %sM%s %sL%s %s" % tuple(
            _n(v) for v in (x, y + 10, x + 10, y, x + w, y, x + w, y + h - 10, x + w - 10, y + h,
                            x, y + h, x, y + 10, x + w - 10, y + 10, x + w - 10, y + h,
                            x + w, y, x + w - 10, y + 10)))
        self.out.append('<path d="%s" %s/>' % (d, a))
        fn = _TECH_ICON.get(c.style.get("techType", "device"))
        if fn:
            # the technology box's facility and equipment icons are outlines only
            self._pen_shape(fn, x + w - 30, y + 15, 15, 15, pt,
                            nofill=c.style.get("techType") in ("facility", "equipment"))

    def _full_shape(self, name, c, x, y, w, h, pt):
        a = self._a(pt)
        if name in ("businessObject", "contract", "product", "representation"):
            if name == "representation":
                self._pen_shape(_ic_representation, x, y, w, h, pt)
                return
            self.out.append('<rect x="%s" y="%s" width="%s" height="%s" %s/>'
                            % (_n(x), _n(y), _n(w), _n(h), a))
            sa = self._a(pt, fill=False)
            lines = []  # one stroke each, as draw.io draws them
            if h >= 15:
                top = "M%s %sL%s %s" % (_n(x), _n(y + 15), _n(x + (0.6 * w if name == "product" else w)), _n(y + 15))
                if name == "product":
                    top += "L%s %s" % (_n(x + 0.6 * w), _n(y))
                lines.append(top)
            if name == "contract" and h >= 30:
                lines.append("M%s %sL%s %s" % (_n(x), _n(y + h - 15), _n(x + w), _n(y + h - 15)))
            for ln in lines:
                self.out.append('<path d="%s" %s/>' % (ln, sa))
            return
        if name == "location":  # a rectangle with the pin outline in its corner
            self.out.append('<rect x="%s" y="%s" width="%s" height="%s" %s/>' % (_n(x), _n(y), _n(w), _n(h), a))
            self._pen_shape(_ic_location_fg, x + w - 20, y + 5, 15, 15, pt)
            return
        if name == "gap":  # the document shape with the gap icon in its corner
            self._pen_shape(_ic_deliverable, x, y, w, h, pt)
            self._pen_shape(_ic_gap_fg, x + w - 20, y + 5, 15, 15, pt)
            return
        fn = _FULL.get(name)
        if fn is None:
            self.out.append(self._rect(x, y, w, h, c.style, a))
        else:
            self._pen_shape(fn, x, y, w, h, pt)

    def _component(self, c, x, y, w, h, pt):
        st = c.style
        jw, jh = _flt(st.get("jettyWidth"), 32.0), _flt(st.get("jettyHeight"), 12.0)
        if c.style.get("shape") == "module":
            jw, jh = _flt(st.get("jettyWidth"), 20.0), _flt(st.get("jettyHeight"), 10.0)
            t = min(jh, h - jh)
            j = min(t + 2 * jh, h - jh)
        else:
            t, j = 0.3 * h - jh / 2.0, 0.7 * h - jh / 2.0
        hw = jw / 2.0
        pts = [(hw, 0), (w, 0), (w, h), (hw, h), (hw, j + jh), (0, j + jh), (0, j), (hw, j),
               (hw, t + jh), (0, t + jh), (0, t), (hw, t)]
        self.out.append('<polygon points="%s" %s/>' % (
            " ".join("%s,%s" % (_n(x + px), _n(y + py)) for px, py in pts), self._a(pt)))



_PATH_TOK = re.compile(r"([A-Za-z])|(-?\d*\.?\d+(?:e-?\d+)?)")


def _arc_extent(p0, a):
    """Points that bound the SVG elliptical arc from p0 with parameters a = rx ry rot large sweep x y
    (the radii corrected as SVG demands): its ends and the extreme points of the whole ellipse that
    the arc passes through."""
    rx, ry = abs(a[0]), abs(a[1])
    x1, y1, x2, y2 = p0[0], p0[1], a[5], a[6]
    if rx == 0 or ry == 0 or (x1 == x2 and y1 == y2):
        return [(x1, y1), (x2, y2)]
    phi = math.radians(a[2])
    cp, sp = math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2.0, (y1 - y2) / 2.0
    x1p, y1p = cp * dx + sp * dy, -sp * dx + cp * dy
    lam = (x1p / rx) ** 2 + (y1p / ry) ** 2
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    co = math.sqrt(max(0.0, num / den)) if den else 0.0
    if bool(a[3]) == bool(a[4]):
        co = -co
    cxp, cyp = co * rx * y1p / ry, -co * ry * x1p / rx
    cx = cp * cxp - sp * cyp + (x1 + x2) / 2.0
    cy = sp * cxp + cp * cyp + (y1 + y2) / 2.0
    t1 = math.atan2((y1p - cyp) / ry, (x1p - cxp) / rx)
    t2 = math.atan2((-y1p - cyp) / ry, (-x1p - cxp) / rx)
    dt = t2 - t1
    if a[4] and dt < 0:
        dt += 2 * math.pi
    elif not a[4] and dt > 0:
        dt -= 2 * math.pi
    pts = [(x1, y1), (x2, y2)]
    # the angles at which x or y of the rotated ellipse is extreme
    cands = []
    tx = math.atan2(-ry * sp, rx * cp)
    ty = math.atan2(ry * cp, rx * sp)
    for t0 in (tx, tx + math.pi, ty, ty + math.pi):
        k = (t0 - t1) / dt if dt else None
        if dt >= 0:
            m = (t0 - t1) % (2 * math.pi)
            ok = m <= dt
        else:
            m = (t1 - t0) % (2 * math.pi)
            ok = m <= -dt
        if ok:
            cands.append(t0)
    for t0 in cands:
        pts.append((cx + rx * math.cos(t0) * cp - ry * math.sin(t0) * sp,
                    cy + rx * math.cos(t0) * sp + ry * math.sin(t0) * cp))
    return pts


def _el_box(e):
    """(x0, y0, x1, y1) of what an SVG element draws, ignoring its stroke, or None. Paths are read for
    their absolute commands (control points count, which can only over-estimate)."""
    tag = e.tag.split("}")[-1]
    f = lambda k: _f(e.get(k), 0.0)
    if tag == "rect":
        return (f("x"), f("y"), f("x") + f("width"), f("y") + f("height"))
    if tag == "ellipse":
        return (f("cx") - f("rx"), f("cy") - f("ry"), f("cx") + f("rx"), f("cy") + f("ry"))
    if tag in ("polygon", "polyline"):
        v = [_f(t, 0.0) for t in re.split(r"[\s,]+", (e.get("points") or "").strip()) if t]
        pts = list(zip(v[0::2], v[1::2]))
    elif tag == "path":
        pts, cmd, nums = [], None, []
        need = {"M": 2, "L": 2, "T": 2, "Q": 4, "S": 4, "C": 6, "A": 7, "H": 1, "V": 1, "Z": 0}
        cx = cy = 0.0

        def flush():
            nonlocal cx, cy
            n = need.get(cmd.upper(), 0) if cmd else 0
            while n and len(nums) >= n:
                a, nums[:] = nums[:n], nums[n:]
                if cmd.isupper():
                    if cmd == "H":
                        cx = a[0]
                    elif cmd == "V":
                        cy = a[0]
                    elif cmd == "A":
                        pts.extend(_arc_extent((cx, cy), a))
                        cx, cy = a[5], a[6]
                    else:
                        for i in range(0, len(a) - 1, 2):
                            pts.append((a[i], a[i + 1]))
                        cx, cy = a[-2], a[-1]
                else:
                    cx, cy = (cx + a[-2], cy + a[-1]) if n > 1 else (cx + a[0], cy)
                pts.append((cx, cy))
        for m in _PATH_TOK.finditer(e.get("d") or ""):
            if m.group(1):
                flush()
                cmd, nums = m.group(1), []
            else:
                nums.append(_f(m.group(2), 0.0))
                flush()
        if not pts:
            return None
    else:
        return None
    if not pts:
        return None
    return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))


class _SCell(object):
    pass


class _Page(object):
    """Draws one draw.io page (an mxGraphModel) as SVG from the cells' own styles and
    geometry. Pure SVG 1.1 presentation attributes: Word, browsers and librsvg draw it."""

    def __init__(self, model, margin=20, background="#ffffff", label_at=None, label_baseline_at=None):
        self.model, self.margin, self.background = model, margin, background
        self.label_at = dict(label_at or {})   # edge id -> where its label is centred (absolute)
        # edge id -> (middle x, first baseline) of its label: the builder's `label_at`, whose y has always
        # been the baseline of the first line; converted to the block's centre once the lines are laid out
        self.label_baseline_at = dict(label_baseline_at or {})
        self.cells, self.kids, self.top = {}, {}, []
        self.bb = None
        self._xf = []            # rotations (degrees, cx, cy) around what is being drawn
        self.edge_paths = []
        self._vsegs, self._hsegs = [], []   # straight pieces of the edges drawn so far (hop finding)
        self._read()

    # -- reading -------------------------------------------------------------
    def _read(self):
        root = self.model.find("root")
        if root is None:
            return
        for w in list(root):
            mx = w if w.tag == "mxCell" else w.find("mxCell")
            if mx is None or w.get("id") is None:
                continue
            c = _SCell()
            c.id, c.w, c.mx = w.get("id"), w, mx
            c.parent = mx.get("parent")
            c.edge = mx.get("edge") == "1"
            c.vertex = mx.get("vertex") == "1"
            c.style = _stylemap(mx.get("style"))
            c.src, c.tgt = mx.get("source"), mx.get("target")
            c.visible = mx.get("visible") != "0" and w.get("visible") != "0"
            c.collapsed = mx.get("collapsed") == "1"
            val = w.get("label") if w is not mx and w.get("label") is not None else mx.get("value")
            c.value = val or ""
            c.subst = w is not mx and w.get("placeholders") == "1"
            g = mx.find("mxGeometry")
            c.geo = g
            c.rel = g is not None and g.get("relative") == "1"
            c.x, c.y = _f(g.get("x") if g is not None else 0), _f(g.get("y") if g is not None else 0)
            c.wd, c.ht = (max(0.0, _f(g.get("width"))), max(0.0, _f(g.get("height")))) if g is not None else (0, 0)
            c.pts, c.sp, c.tp, c.off = [], None, None, (0.0, 0.0)
            if g is not None:
                for arr in g.findall("Array"):
                    if arr.get("as") == "points":
                        c.pts = [(_f(p.get("x")), _f(p.get("y"))) for p in arr.findall("mxPoint")]
                for p in g.findall("mxPoint"):
                    xy = (_f(p.get("x")), _f(p.get("y")))
                    if p.get("as") == "sourcePoint":
                        c.sp = xy
                    elif p.get("as") == "targetPoint":
                        c.tp = xy
                    elif p.get("as") == "offset":
                        c.off = xy
            self.cells[c.id] = c
            if c.id == "0":
                continue
            if c.parent in (None, "0") and (c.parent is not None or c.id != "1"):
                self.top.append(c.id)
            else:
                self.kids.setdefault(c.parent, []).append(c.id)
        self._box = {}
        self._done = set()
        for c in self.cells.values():
            if c.subst and c.value:
                c.value = self._placeholders(c)

    def _placeholders(self, c):
        """%name% in a label: the cell's own attributes, its id/width/height, then those of its
        ancestors, as draw.io resolves them."""
        def look(m):
            key = m.group(1)
            if key == "":
                return "%"
            cur, seen = c, 0
            while cur is not None and seen < 30:
                if cur.w is not cur.mx and cur.w.get(key) is not None:
                    return cur.w.get(key)
                if cur is c and key in ("width", "height", "id"):
                    return {"width": _n(c.wd), "height": _n(c.ht), "id": c.id}[key]
                cur, seen = self.cells.get(cur.parent), seen + 1
            return m.group(0)
        return re.sub(r"%([^%\n]*)%", look, c.value)

    def _origin(self, c):
        """Absolute origin of the parent of c."""
        p = self.cells.get(c.parent)
        if p is None or not (p.vertex):
            return 0.0, 0.0
        x, y, _, _ = self.box(p)
        return x, y

    def box(self, c):
        """Absolute (x, y, w, h) of a cell. Parents are placed first, walking up without recursion."""
        if c.id in self._box:
            return self._box[c.id]
        chain, cur = [], c
        while cur is not None and cur.id not in self._box:
            self._box[cur.id] = (0.0, 0.0, 0.0, 0.0)      # guards parent loops
            chain.append(cur)
            p = self.cells.get(cur.parent)
            cur = p if p is not None and p.vertex else None
        for cell in reversed(chain):
            self._box[cell.id] = self._place(cell)
        return self._box[c.id]

    def _place(self, c):
        p = self.cells.get(c.parent)
        if p is not None and p.edge and c.rel:
            # a label child of a line sits at the line's label point (top left corner)
            pts = self._route(p)
            if len(pts) >= 2:
                lx, ly = self._label_point(pts, c.x, c.y, True, c.off)
                return (lx, ly, c.wd, c.ht)
            return (0.0, 0.0, c.wd, c.ht)     # no line, no state: the child is not drawn (see _draw)
        pbox = self._box.get(p.id) if p is not None and p.vertex else None
        b = _place_geo(c.geo, pbox)
        if c.rel and pbox is not None:
            # mxGraphView.updateVertexState: a relative child (a port) turns with its parent
            alpha = math.radians(_f(p.style.get("rotation"), 0.0))
            if alpha:
                pcx, pcy = pbox[0] + pbox[2] / 2.0, pbox[1] + pbox[3] / 2.0
                dx, dy = b[0] + b[2] / 2.0 - pcx, b[1] + b[3] / 2.0 - pcy
                nx = pcx + dx * math.cos(alpha) - dy * math.sin(alpha)
                ny = pcy + dx * math.sin(alpha) + dy * math.cos(alpha)
                b = (nx - b[2] / 2.0, ny - b[3] / 2.0, b[2], b[3])
        return b

    # -- output helpers --------------------------------------------------------
    def _extend(self, x, y, w=0.0, h=0.0):
        """Grow the page bounds by a rectangle, seen through the rotations in force."""
        pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        for deg, cx, cy in reversed(self._xf):
            a = math.radians(deg)
            pts = [(cx + (px - cx) * math.cos(a) - (py - cy) * math.sin(a),
                    cy + (px - cx) * math.sin(a) + (py - cy) * math.cos(a)) for px, py in pts]
        lo_x, hi_x = min(p[0] for p in pts), max(p[0] for p in pts)
        lo_y, hi_y = min(p[1] for p in pts), max(p[1] for p in pts)
        if self.bb is None:
            self.bb = [lo_x, lo_y, hi_x, hi_y]
        else:
            self.bb = [min(self.bb[0], lo_x), min(self.bb[1], lo_y),
                       max(self.bb[2], hi_x), max(self.bb[3], hi_y)]

    def _el(self, parent, tag, **attrs):
        e = ET.SubElement(parent, tag)
        for k, v in attrs.items():
            if v is not None:
                e.set(k.replace("_", "-"), v if isinstance(v, str) else _n(v))
        return e

    def _paint(self, c, fill_default="#ffffff"):
        """fill / stroke attributes of a vertex from its style."""
        st = c.style
        a = {}
        fill, fa = _colour_a(st.get("fillColor"), fill_default)
        stroke, sa = _colour_a(st.get("strokeColor"), "#000000")
        a["fill"] = fill or "none"
        a["stroke"] = stroke or "none"
        sw = _f(st.get("strokeWidth"), 1.0)
        if stroke and sw != 1:
            a["stroke-width"] = _n(sw)
        fo = (fa if fa is not None else 1.0) * min(max(_f(st.get("fillOpacity"), 100), 0.0), 100.0) / 100.0
        so = (sa if sa is not None else 1.0) * min(max(_f(st.get("strokeOpacity"), 100), 0.0), 100.0) / 100.0
        if fill and fo < 1.0:
            a["fill-opacity"] = _n(fo)
        if stroke and so < 1.0:
            a["stroke-opacity"] = _n(so)
        if stroke and st.get("dashed") == "1":
            pat = st.get("dashPattern", "3 3").replace(",", " ").split()
            k = 1.0 if st.get("fixDash") == "1" else max(sw, 1.0)
            a["stroke-dasharray"] = " ".join(_n(_f(p) * k) for p in pat if _f(p) > 0) or "3 3"
        return a

    # -- the page ----------------------------------------------------------------
    def render(self):
        svg = ET.Element("svg", xmlns="http://www.w3.org/2000/svg", version="1.1")
        body = ET.Element("g", transform="translate(0.5 0.5)")   # draw.io draws on half pixels
        for i in self.top:
            self._draw(body, i, True)
        if self.bb is None:
            self.bb = [0.0, 0.0, 100.0, 60.0]
        m = self.margin
        x0, y0 = math.floor(self.bb[0] - m), math.floor(self.bb[1] - m)
        w, h = math.ceil(self.bb[2] + m) - x0, math.ceil(self.bb[3] + m) - y0
        w, h = max(w, 1), max(h, 1)     # an empty or one-dimensional picture still has a viewport
        svg.set("width", "%dpx" % w)
        svg.set("height", "%dpx" % h)
        svg.set("viewBox", "%d %d %d %d" % (x0, y0, w, h))
        if self.background:
            self._el(svg, "rect", x=x0, y=y0, width=w, height=h, fill=self.background)
        svg.append(body)
        return svg

    def _draw(self, parent, cid, visible):
        """Draw a cell and, in order, everything under it (a stack, not recursion: containers may nest
        deeper than Python's call stack)."""
        stack = [(cid, visible)]
        done = self._done
        while stack:
            cid, visible = stack.pop()
            c = self.cells.get(cid)
            if c is None or cid in done or not c.visible or not visible:
                continue
            done.add(cid)          # a cell is drawn once, whatever a malformed tree says of its parents
            try:
                if c.edge:
                    self._edge(parent, c)
                elif c.vertex:
                    self._vertex(parent, c)
            except Exception:  # one odd cell must never lose the picture
                pass
            if c.edge and not self._drawn_edge(c):
                continue       # mxGraphView.updateEdgeState clear(edge, true): the edge's children go too
            for k in reversed(self.kids.get(cid, [])):
                stack.append((k, not c.collapsed))

    # -- vertices ----------------------------------------------------------------------
    def _shape_of(self, c):
        st = c.style
        shape = st.get("shape") or st.get("_base") or "rect"
        s = shape.lower()
        if shape.startswith("mxgraph.archimate3."):
            return "archimate"
        if shape in _TEMPLATE_SHAPES:
            return "template"
        if s == "umlactor":
            return "actor"
        if "c4.person" in s:
            return "person"
        if s in ("mxgraph.c4.webbrowsercontainer", "mxgraph.c4.webbrowsercontainer2"):
            return "browser"
        if s == "mxgraph.c4.mobiledevicecontainer":
            return "mobile"
        if s == "cylinder3":
            return "cylinder3"
        if s == "cylinder":
            return "cylinder"
        if s == "hexagon":
            return "hexagon"
        if s == "ellipse":
            return "ellipse"
        if s == "doubleellipse":
            return "doubleellipse"
        if s in ("rhombus", "triangle", "swimlane", "text", "group", "line", "label", "note"):
            return s
        return "rect"

    def _vertex(self, parent, c):
        x, y, w, h = self.box(c)
        st = c.style
        shape = self._shape_of(c)
        rot = _f(st.get("rotation"), 0.0)
        cx, cy = x + w / 2.0, y + h / 2.0
        # mxShape: a shape with a direction (or flips) is painted into a turned box; its text keeps
        # the cell's own rotation alone
        turn, (px, py, pw, ph) = _sv_shape_turn(st, x, y, w, h, rot, is_pool=False)
        rot_tf = "rotate(%s,%s,%s)" % (_fx(rot), _fx(cx), _fx(cy)) if rot else None
        g = self._el(parent, "g")
        pg = self._el(g, "g", transform=turn[1] if turn else rot_tf)
        lg = self._el(g, "g", transform=rot_tf)
        shape_rot = turn[0] if turn else rot
        self._xf = [(shape_rot, cx, cy)] if shape_rot else []
        sw = _f(st.get("strokeWidth"), 1.0)
        # draw.io draws on half pixels; an even stroke width is not shifted
        even = round(sw) % 2 == 0 or (st.get("strokeColor") or "").lower() == "none"
        sg = None
        try:
            if st.get("shadow") == "1":
                self._shadow(pg, c, px, py, pw, ph, shape, even)
            sg = self._el(pg, "g", transform="translate(-0.5,-0.5)" if even else None)
            self._vertex_body(sg, c, px, py, pw, ph, shape)
            self._xf = [(rot, cx, cy)] if rot else []
            self._vertex_label(lg, c, shape)
        finally:
            self._xf = []

    def _shadow(self, g, c, x, y, w, h, shape, even):
        """shadow=1. draw.io gives the shape's node a CSS drop-shadow filter, which Word cannot read.
        This is the same outline again, offset by shadowOffsetX/Y (draw.io's own 2 and 3), in
        shadowColor (#000000) at shadowOpacity (25 %), underneath the shape and without the blur
        (shadowBlur, 2 in draw.io): a hard-edged copy about a pixel wider than the blurred one."""
        st = c.style
        dx, dy = _f(st.get("shadowOffsetX"), 2.0), _f(st.get("shadowOffsetY"), 3.0)
        colour, ca = _colour_a(st.get("shadowColor"), "#000000")
        colour = colour or "#000000"
        alpha = min(max(_f(st.get("shadowOpacity"), 25.0), 0.0), 100.0) / 100.0 * (ca if ca is not None else 1.0)
        off = -0.5 if even else 0.0
        tg = self._el(g, "g", transform="translate(%s,%s)" % (_fx(dx + off), _fx(dy + off)))
        self._vertex_body(tg, c, x, y, w, h, shape)
        self._extend(x + dx, y + dy, w, h)
        for e in tg.iter():
            if e is tg:
                continue
            for k in ("fill", "stroke"):
                v = e.get(k)
                if v is not None and v != "none":
                    e.set(k, colour)
                    e.set(k + "-opacity", _n(alpha * float(e.get(k + "-opacity", "1"))))
            if e.get("opacity") is not None:
                e.attrib.pop("opacity")

    def _vertex_body(self, g, c, x, y, w, h, shape):
        """The shape's painting. draw.io multiplies the overall ``opacity`` into every fill and every
        stroke (mxSvgCanvas2D); only ``opacityGroup=1`` composites the finished shape as one layer."""
        st = c.style
        st_op = st.get("opacity")
        op = _f(st_op, 100)
        if op >= 100:
            return self._vertex_paint(g, c, x, y, w, h, shape)
        if st.get("opacityGroup") == "1":
            # one layer for the whole shape (every painter, the BPMN and ArchiMate ones included):
            # the shapes inside paint at full opacity and the layer is dimmed
            st["opacity"] = "100"
            try:
                self._vertex_paint(self._el(g, "g", opacity=_n(min(max(op, 0.0), 100.0) / 100.0)), c, x, y, w, h, shape)
            finally:
                st["opacity"] = st_op
            return None
        if shape in ("archimate", "template"):
            return self._vertex_paint(g, c, x, y, w, h, shape)
        tmp = self._el(g, "g")
        self._vertex_paint(tmp, c, x, y, w, h, shape)
        alpha = min(max(op, 0.0), 100.0) / 100.0
        for e in tmp.iter():
            if e is tmp:
                continue
            for k in ("fill", "stroke"):
                v = e.get(k)
                if v is not None and v != "none":
                    e.set(k + "-opacity", _n(alpha * float(e.get(k + "-opacity", "1"))))
        g.remove(tmp)
        for ch in list(tmp):
            g.append(ch)

    def _vertex_paint(self, g, c, x, y, w, h, shape):
        st = c.style
        grow = max(0.0, _f(st.get("strokeWidth"), 1.0)) / 2.0 if st.get("strokeColor") != "none" else 0.0
        self._extend(x - grow, y - grow, w + 2 * grow, h + 2 * grow)    # the stroke is half outside
        sg = g
        op = _f(st.get("opacity"), 100)
        fill_default = "none" if shape in ("text", "group", "line") else "#ffffff"
        a = self._paint(c, fill_default)
        if shape in ("text", "group") and "strokeColor" not in st:
            a["stroke"] = "none"
        r = 0.0
        if st.get("rounded") == "1" and shape in ("rect", "swimlane", "label"):
            if st.get("absoluteArcSize") == "1":
                r = _f(st.get("arcSize"), 20) / 2.0
            else:
                r = min(w, h) * _f(st.get("arcSize"), 15) / 100.0
            r = min(r, w / 2.0, h / 2.0)
        if shape == "archimate":
            self._archimate(sg, c, x, y, w, h)
        elif shape == "template":
            plain = {k: v for k, v in st.items() if k != "rotation"}
            if not _bpmn_shape(sg, plain, x, y, w, h):
                self._el(sg, "rect", x=x, y=y, width=w, height=h, **a)
        elif shape == "actor":
            self._actor(sg, x, y, w, h, a)
        elif shape == "person":
            self._person(sg, x, y, w, h, a, c)
        elif shape == "browser":
            self._browser(sg, x, y, w, h, c)
        elif shape == "mobile":
            self._mobile(sg, x, y, w, h, c)
        elif shape == "cylinder3":
            self._cylinder(sg, x, y, w, h, c, a)
        elif shape == "cylinder":
            self._cylinder_native(sg, x, y, w, h, a, c.style)
        elif shape == "hexagon":
            self._hexagon(sg, x, y, w, h, c, a)
        elif shape == "ellipse":
            self._el(sg, "ellipse", cx=x + w / 2, cy=y + h / 2, rx=w / 2, ry=h / 2, **a)
        elif shape == "doubleellipse":
            self._el(sg, "ellipse", cx=x + w / 2, cy=y + h / 2, rx=w / 2, ry=h / 2, **a)
            m = self._ring_margin(c, w, h)
            if w - 2 * m > 0 and h - 2 * m > 0 and a["stroke"] != "none":
                ring = {k: v for k, v in a.items() if not k.startswith("fill")}
                ring["fill"] = "none"
                self._el(sg, "ellipse", cx=x + w / 2, cy=y + h / 2, rx=w / 2 - m, ry=h / 2 - m, **ring)
        elif shape == "line":
            # mxLine: one stroked line through the middle of the box, never a filled outline
            if a["stroke"] != "none":
                ln = {k: v for k, v in a.items() if not k.startswith("fill")}
                ln["fill"] = "none"
                self._el(sg, "path", d="M %s %s L %s %s" % (_fx(x), _fx(y + h / 2.0), _fx(x + w),
                                                            _fx(y + h / 2.0)), **ln)
        elif shape == "rhombus":
            pts = [(x + w / 2, y), (x + w, y + h / 2), (x + w / 2, y + h), (x, y + h / 2)]
            if st.get("rounded") == "1":
                # mxRhombus: addPoints with isRounded and arcSize / 2 (arcSize 20 unless set)
                self._el(sg, "path", d=_poly_path(pts, _f(st.get("arcSize"), 20) / 2.0), **a)
            else:
                self._el(sg, "polygon", points=self._pts(pts), **a)
        elif shape == "triangle":
            # mxTriangle always paints the east-pointing triangle; direction and flips turn the box
            # (_sv_shape_turn), so applying the direction here again would turn it twice.
            tri = [(x, y), (x + w, y + h / 2), (x, y + h)]
            if st.get("rounded") == "1":
                # mxShape.addPoints: the corners are cut arcSize / 2 along each side
                self._el(sg, "path", d=_poly_path(tri, _f(st.get("arcSize"), 20) / 2.0), **a)
            else:
                self._el(sg, "polygon", points=self._pts(tri), **a)
        elif shape == "note":
            k = min(max(_f(st.get("size"), 30), 0), w, h)
            self._el(sg, "polygon", points=self._pts([(x, y), (x + w - k, y), (x + w, y + k),
                                                     (x + w, y + h), (x, y + h)]), **a)
            b = dict(a)
            b["fill"] = "none"
            self._el(sg, "polyline", points=self._pts([(x + w - k, y), (x + w - k, y + k),
                                                      (x + w, y + k)]), **b)
        elif shape == "swimlane":
            self._swimlane(sg, x, y, w, h, c, a, r)
        elif shape in ("text", "group"):
            if a["fill"] != "none" or a["stroke"] != "none":
                self._el(sg, "rect", x=x, y=y, width=w, height=h, **a)
        else:
            self._el(sg, "rect", x=x, y=y, width=w, height=h, rx=r or None, ry=r or None, **a)

    @staticmethod
    def _ring_margin(c, w, h):
        """mxDoubleEllipse: the gap between the two rings (also the label's inset)."""
        st = c.style
        return _f(st.get("margin"), min(3 + _f(st.get("strokeWidth"), 1.0), min(w / 5.0, h / 5.0)))

    def _actor(self, g, x, y, w, h, a):
        """draw.io's UML actor: a head, then one stroked path of body, arms and legs."""
        self._el(g, "ellipse", cx=x + w / 2, cy=y + h / 8, rx=w / 4, ry=h / 8, **a)
        b = dict(a)
        b["fill"] = "none"
        d = ("M%s,%sL%s,%sM%s,%sL%s,%sM%s,%sL%s,%sM%s,%sL%s,%sM%s,%sL%s,%s" % tuple(_n(v) for v in (
            x + w / 2, y + h / 4, x + w / 2, y + 2 * h / 3,
            x + w / 2, y + h / 3, x, y + h / 3,
            x + w / 2, y + h / 3, x + w, y + h / 3,
            x + w / 2, y + 2 * h / 3, x, y + h,
            x + w / 2, y + 2 * h / 3, x + w, y + h)))
        self._el(g, "path", d=d, **b)

    def _archimate(self, g, c, x, y, w, h):
        """ArchiMate 3 stencils, painted by the harvested/ported routines into markup."""
        st = c.style
        brush = _ArchimateBrush(st, {st["_base"]} if "_base" in st else set())
        shape = st.get("shape", "")
        pt = brush._paint(brush)
        layer = pt["alpha"] if st.get("opacityGroup") == "1" and pt["alpha"] < 0.999 else None
        if layer is not None:
            pt["alpha"] = 1.0       # opacityGroup=1: the whole shape is one layer, not per paint
        if shape == "mxgraph.archimate3.application":
            brush._archimate_box(brush, x, y, w, h, pt)
        elif shape == "mxgraph.archimate3.tech":
            brush._tech_box(brush, x, y, w, h, pt)
        else:
            brush._full_shape(shape.split(".")[-1], brush, x, y, w, h, pt)
        frag = ET.fromstring("<g>%s</g>" % "".join(brush.out))
        if layer is not None:
            g = ET.SubElement(g, "g", opacity=_n(layer))
        for child in frag:
            g.append(child)

    @staticmethod
    def _pts(pts):
        return " ".join("%s,%s" % (_n(px), _n(py)) for px, py in pts)

    def _person(self, g, x, y, w, h, a, c=None):
        """mxShapeC4Person2 (head diameter .45 of the smaller side) and mxShapeC4Person (the smaller of
        half the width and a third of the height); the body's corners have the head's radius."""
        v1 = c is not None and (c.style.get("shape") or "").lower() == "mxgraph.c4.person"
        dia = min(w / 2.0, h / 3.0) if v1 else min(0.45 * w, 0.45 * h)
        hr = dia / 2.0
        top = y + 0.8 * dia
        k = min(hr, w / 2.0, (y + h - top) / 2.0)
        head = dict(cx=x + w / 2.0, cy=y + hr, rx=hr, ry=hr)
        self._el(g, "ellipse", **dict(head, **a))
        d = ("M%s,%sA%s,%s 0 0 1 %s,%sL%s,%sA%s,%s 0 0 1 %s,%sL%s,%sA%s,%s 0 0 1 %s,%s"
             "L%s,%sA%s,%s 0 0 1 %s,%sZ" % tuple(_n(v) for v in (
                 x, top + k, k, k, x + k, top, x + w - k, top, k, k, x + w, top + k,
                 x + w, y + h - k, k, k, x + w - k, y + h, x + k, y + h, k, k, x, y + h - k)))
        self._el(g, "path", d=d, **a)
        self._el(g, "ellipse", **dict(head, **a))

    def _c4_paints(self, c):
        """Paint attributes of the C4 browser and device frames, as draw.io's canvas holds them:
        the frame is FILLED with strokeColor and OUTLINED with strokeColor2 (width and dash from the
        style), the inner pieces are filled with fillColor and never outlined; every colour keeps its
        own alpha, and fillOpacity / strokeOpacity apply to every fill / stroke."""
        st = c.style
        fop = min(max(_f(st.get("fillOpacity"), 100), 0.0), 100.0) / 100.0
        sop = min(max(_f(st.get("strokeOpacity"), 100), 0.0), 100.0) / 100.0
        sw = _f(st.get("strokeWidth"), 1.0)

        def fills(paint, al):
            d = {"fill": paint or "none", "stroke": "none"}
            o = (al if al is not None else 1.0) * fop
            if paint and o < 1.0:
                d["fill-opacity"] = _n(o)
            return d
        ff, ffa = _colour_a(st.get("strokeColor"), "#000000")
        frame = fills(ff, ffa)
        line, la = _colour_a(st.get("strokeColor2"), "#0E7DAD")
        frame["stroke"] = line or "none"
        if line:
            if sw != 1:
                frame["stroke-width"] = _n(sw)
            o = (la if la is not None else 1.0) * sop
            if o < 1.0:
                frame["stroke-opacity"] = _n(o)
            if st.get("dashed") == "1":
                dash = _sv_dash(st, sw)
                if dash:
                    frame["stroke-dasharray"] = dash
        inner, ia = _colour_a(st.get("fillColor"), "#ffffff")
        return frame, fills(inner, ia), fop

    def _browser(self, g, x, y, w, h, c):
        """mxShapeC4WebBrowserContainer(2): a rounded frame, then (when there is room) the tab strip
        and the page area as one filled path. The first version fills the inner pieces #23A2D9 and
        paints its frame in the cell's own fill and stroke."""
        if (c.style.get("shape") or "").lower().endswith("webbrowsercontainer"):
            a = self._paint(c, "#ffffff")
            frame = a
            _, inner, fop = self._c4_paints(c)
            inner = {"fill": "#23A2D9", "stroke": "none"}
            if fop < 1.0:
                inner["fill-opacity"] = _n(fop)
        else:
            frame, inner, _ = self._c4_paints(c)

        def arc(r, ex, ey):
            return "A%s,%s 0 0 1 %s,%s" % (_n(r), _n(r), _n(x + ex), _n(y + ey))

        def mv(px, py):
            return "M%s,%s" % (_n(x + px), _n(y + py))

        def ln(px, py):
            return "L%s,%s" % (_n(x + px), _n(y + py))

        def pill(x0, y0, x1, y1, r):
            return mv(x0, y0 + r) + arc(r, x0 + r, y0) + ln(x1 - r, y0) + arc(r, x1, y0 + r) \
                + ln(x1, y1 - r) + arc(r, x1 - r, y1) + ln(x0 + r, y1) + arc(r, x0, y1 - r) + "Z"
        self._el(g, "path", d=pill(0, 0, w, h, 8), **frame)
        if w > 61 and h > 39:
            tabs = [(5, 5, w - 56, 17), (w - 51, 5, w - 39, 17), (w - 34, 5, w - 22, 17), (w - 17, 5, w - 5, 17)]
            d = "".join(pill(x0, y0, x1, y1, 3) for x0, y0, x1, y1 in tabs)
            d += pill(5, 22, w - 5, h - 5, 8)
            self._el(g, "path", d=d, **inner)

    def _mobile(self, g, x, y, w, h, c):
        """mxShapeC4MobileDeviceContainer: a rounded frame (radius 12), then the screen, the speaker
        slot and the button, when there is room (bezels 8 and 24, by orientation)."""
        frame, inner, _ = self._c4_paints(c)
        self._el(g, "rect", x=x, y=y, width=w, height=h, rx=12, ry=12, **frame)
        portrait = h > w
        bx, by = (8, 24) if portrait else (24, 8)
        if w > 2 * bx + 24 and h > 2 * by + 24:
            self._el(g, "rect", x=x + bx, y=y + by, width=w - 2 * bx, height=h - 2 * by, rx=4, ry=4, **inner)
            if portrait:
                self._el(g, "rect", x=x + (w - 24) / 2.0, y=y + (24 - 4) / 2.0, width=24, height=4, rx=2, ry=2, **inner)
                self._el(g, "ellipse", cx=x + w / 2.0, cy=y + h - (24 + 10) / 2.0 + 5, rx=5, ry=5, **inner)
            else:
                self._el(g, "rect", x=x + (24 - 4) / 2.0, y=y + (h - 24) / 2.0, width=4, height=24, rx=2, ry=2, **inner)
                self._el(g, "ellipse", cx=x + w - (24 + 10) / 2.0 + 5, cy=y + h / 2.0, rx=5, ry=5, **inner)

    def _cylinder(self, g, x, y, w, h, c, a):
        """cylinder3, drawn upright into the (already turned) box."""
        size = min(max(_f(c.style.get("size"), 15), 0), h / 2.0)

        def build(tpl, rim):
            out = []
            for t in tpl:
                if isinstance(t, str):
                    out.append(t)
                    continue
                fx, (kind, v) = t if not rim else (t[0], ("t", t[1]))
                py = y + v * size if kind == "t" else y + h - v * size
                out.append("%s,%s" % (_n(x + fx * w), _n(py)))
            s = ""
            for t in out:
                s += t if t in "MLCZ" else (" " if s and s[-1] not in "MLC" else "") + t
            return s.replace("C ", "C").replace("L ", "L").replace("M ", "M")
        self._el(g, "path", d=build(_CYL_MAIN, False), **a)
        b = dict(a)
        b["fill"] = "none"
        self._el(g, "path", d=build(_CYL_RIM, True), **b)

    def _cylinder_native(self, g, x, y, w, h, a, st=None):
        """shape=cylinder, mxCylinder.redrawPath: a lip of min(40, round(h / 5)); the body's curves
        reach a third of the lip beyond the top and bottom, the front rim of the lid is a stroke of
        its own. With a fill the body is painted, then the rim; with none the rim comes first."""
        b = min(40.0, math.floor(h / 5.0 + 0.5))
        sz = (st or {}).get("size")
        if sz is not None:      # Graph.js's override: an explicit size is a fraction of the height
            b = h * max(0.0, min(1.0, _f(sz, 0.0)))
        body = ("M%s,%sC%s,%s %s,%s %s,%sL%s,%sC%s,%s %s,%s %s,%sZ" % tuple(_n(v) for v in (
            x, y + b, x, y - b / 3.0, x + w, y - b / 3.0, x + w, y + b, x + w, y + h - b,
            x + w, y + h + b / 3.0, x, y + h + b / 3.0, x, y + h - b)))
        rim = "M%s,%sC%s,%s %s,%s %s,%s" % tuple(_n(v) for v in (x, y + b, x, y + 2 * b, x + w, y + 2 * b, x + w, y + b))
        line = dict(a)
        line["fill"] = "none"
        line.pop("fill-opacity", None)
        if a.get("fill", "none") == "none":
            self._el(g, "path", d=rim, **line)
            self._el(g, "path", d=body, **a)
        else:
            self._el(g, "path", d=body, **a)
            self._el(g, "path", d=rim, **line)

    def _hexagon(self, g, x, y, w, h, c, a):
        st = c.style
        # HexagonShape.redrawPath: a fixed inset (default 20, at most half the width) or a fraction
        # of the width (default .25, clamped to 0..1: the points may pass the middle)
        if st.get("fixedSize", "0") != "0":
            s = max(0.0, min(w / 2.0, _f(st.get("size"), 20.0)))
        else:
            s = w * max(0.0, min(1.0, _f(st.get("size"), 0.25)))
        pts = [(x + s, y), (x + w - s, y), (x + w, y + h / 2), (x + w - s, y + h),
               (x + s, y + h), (x, y + h / 2)]
        r = 0.0
        if st.get("rounded") == "1":
            r = _f(st.get("arcSize"), 20) / 2.0
        self._el(g, "path", d=_poly_path(pts, r), **a)

    def _swimlane(self, g, x, y, w, h, c, a, r):
        """draw.io's swimlane: a header (open on the body side), a body and the line between them,
        as three paths, so dashes and joins fall where draw.io's do."""
        st = c.style
        horiz = st.get("horizontal") != "0"
        start = min(_f(st.get("startSize"), 23), h if horiz else w)
        body = dict(a)
        sf, sfa = _colour_a(st.get("swimlaneFillColor"), None)
        body["fill"] = sf or "none"
        # the body has its own colour alpha; the shape's fillOpacity is shared, the header's colour alpha is not
        body.pop("fill-opacity", None)
        bfo = (sfa if sfa is not None else 1.0) * min(max(_f(st.get("fillOpacity"), 100), 0.0), 100.0) / 100.0
        if sf and bfo < 1.0:
            body["fill-opacity"] = _n(bfo)
        line = dict(a)
        line["fill"] = "none"
        line.pop("fill-opacity", None)
        rounded = st.get("rounded") == "1"
        if not rounded:
            arc = 0.0
        elif st.get("absoluteArcSize") == "1":
            arc = min(start, _f(st.get("arcSize"), 20) / 2.0)
        else:
            arc = min(start, start * _f(st.get("arcSize"), 15) / 100.0 * 3)

        def P(*pts):
            return "".join(("M" if i == 0 else "L") + "%s,%s" % (_n(x + px), _n(y + py))
                           for i, (px, py) in enumerate(pts))
        if horiz:
            k = min(w / 2.0, arc)
            if rounded:
                head = ("M%s,%sL%s,%sQ%s,%s %s,%sL%s,%sQ%s,%s %s,%sL%s,%s" % tuple(_n(v) for v in (
                    x + w, y + start, x + w, y + arc, x + w, y, x + w - k, y, x + k, y, x, y,
                    x, y + arc, x, y + start)))
                tail = ("M%s,%sL%s,%sQ%s,%s %s,%sL%s,%sQ%s,%s %s,%sL%s,%s" % tuple(_n(v) for v in (
                    x, y + start, x, y + h - arc, x, y + h, x + k, y + h, x + w - k, y + h, x + w, y + h,
                    x + w, y + h - arc, x + w, y + start)))
            else:
                head, tail = P((0, start), (0, 0), (w, 0), (w, start)), P((0, start), (0, h), (w, h), (w, start))
            rule = P((0, start), (w, start))
            has_body = h > start
        else:
            k = min(h / 2.0, arc)
            if rounded:
                head = ("M%s,%sL%s,%sQ%s,%s %s,%sL%s,%sQ%s,%s %s,%sL%s,%s" % tuple(_n(v) for v in (
                    x + start, y + h, x + arc, y + h, x, y + h, x, y + h - k, x, y + k, x, y,
                    x + arc, y, x + start, y)))
                tail = ("M%s,%sL%s,%sQ%s,%s %s,%sL%s,%sQ%s,%s %s,%sL%s,%s" % tuple(_n(v) for v in (
                    x + start, y, x + w - arc, y, x + w, y, x + w, y + k, x + w, y + h - k, x + w, y + h,
                    x + w - arc, y + h, x + start, y + h)))
            else:
                head, tail = P((start, 0), (0, 0), (0, h), (start, h)), P((start, 0), (w, 0), (w, h), (start, h))
            rule = P((start, 0), (start, h))
            has_body = w > start
        self._el(g, "path", d=head, stroke_miterlimit=10, **a)
        if has_body:
            self._el(g, "path", d=tail, stroke_miterlimit=10, **body)
        if _js_is1(st, "swimlaneLine", 1) and start != 0:       # paintDivider: swimlaneLine=1 and a header
            self._el(g, "path", d=rule, stroke_miterlimit=10, **line)

    # -- labels ------------------------------------------------------------------------------
    def _base(self, c, default_size):
        st = c.style
        fs = _f(st.get("fontSize"), default_size)
        fst = int(_f(st.get("fontStyle"), 0))
        return {"size": fs, "bold": bool(fst & 1), "italic": bool(fst & 2), "ul": bool(fst & 4),
                "color": _colour8(st.get("fontColor"), "#000000") or "#000000",
                "face": st.get("fontFamily"), "align": None}

    def _lines(self, c, base):
        st = c.style
        return _html_lines(c.value, st.get("html") == "1", base, st.get("nl2Br") != "0")

    def _text_group(self, g, c):
        """The group a label goes into: dimmed by textOpacity."""
        op = _f(c.style.get("textOpacity"), 100)
        return self._el(g, "g", opacity=_n(max(op, 0) / 100.0)) if op < 100 else g

    def _vertex_label(self, g, c, shape):
        if c.value == "" or c.style.get("noLabel") == "1":
            return
        x, y, w, h = self.box(c)
        st = c.style
        base = self._base(c, 12)
        self._cur_base_size = base["size"]
        html = st.get("html") == "1"
        lines = self._lines(c, base)
        if not lines:
            return
        g = self._text_group(g, c)
        l = t = r = b = 0.0
        if shape == "person":
            # mxShapeC4Person2 / mxShapeC4Person getLabelMargins: the label starts below the head
            if (st.get("shape") or "").lower() == "mxgraph.c4.person":
                t = 0.8 * min(w / 2.0, h / 3.0)
            else:
                t = 0.8 * min(0.45 * w, 0.45 * h)
        elif shape == "cylinder3" and st.get("boundedLbl") not in (None, ""):
            # cylinder3.getLabelMargins: below the lid (twice the lip) and a little off the bottom
            q = _f(st.get("size"), 15)      # (a lid of "0" is a non-empty string: still truthy in JS)
            top, bot = min(h, 2 * q), max(0.0, 0.3 * q)
            d = st.get("direction", "east")
            if d == "south":
                l, r = bot, top
            elif d == "north":
                l, r = top, bot
            elif d == "west":
                t, b = bot, top
            else:
                t, b = top, bot
        elif shape == "cylinder" and st.get("boundedLbl") not in (None, ""):
            # mxCylinder.getLabelMargins: below the lid, min(40, 2 * size * height) (size .15 by default)
            top = min(40.0, h * 2 * _f(st.get("size"), 0.15))
            d = st.get("direction", "east")
            if d == "south":
                r = top
            elif d == "north":
                l = top
            elif d == "west":
                b = top
            else:
                t = top
        elif shape == "mobile" and st.get("boundedLbl") not in (None, ""):
            if h > w:
                l, t, r, b = 8, 24, 8, 24
            else:
                l, t, r, b = 24, 8, 24, 8
        elif shape == "doubleellipse":
            l = r = t = b = self._ring_margin(c, w, h)
        rx, ry, rw, rh = x, y, w, h
        lp, vlp = st.get("labelPosition", "center"), st.get("verticalLabelPosition", "middle")
        centred = lp == "center" and vlp == "middle"
        if not centred:        # mxCellRenderer.getLabelBounds: a shape's own label bounds only then
            l = t = r = b = 0.0
        lw = _f(st.get("labelWidth"), None) if st.get("labelWidth") not in (None, "") else None
        # mxGraphView.updateVertexLabelOffset: where the label box starts, from labelPosition,
        # labelWidth and align
        offx, offy = 0.0, 0.0
        if lp == "right":
            offx += w
        elif lp == "left":
            offx -= w if lw is None else lw
        elif lw is not None:
            k = {"right": 1.0, "left": 0.0}.get(st.get("align", "center"), 0.5)
            offx -= (lw - w) * k
        if vlp == "bottom":
            offy += h
        elif vlp == "top":
            offy -= h
        # the geometry's own offset moves the label of a vertex (relative geometry has none)
        if c.geo is not None and not c.rel:
            gx, gy = c.off
            if st.get("horizontal") == "0":     # the offset is turned with the upright label box
                gx, gy = gy, gx
            offx, offy = offx + gx, offy + gy
        rx, ry = rx + offx, ry + offy
        rect = (rx + l, ry + t, rw - l - r, rh - t - b)
        if lw is not None:
            rect = (rect[0], rect[1], lw, rect[3])
        self._label_fixed_width = lw is not None
        self._label_pos = (lp, vlp)
        rot = None
        if shape == "swimlane" and centred:
            if st.get("horizontal") == "0":
                # draw.io lays a vertical-text label out in the box turned upright, then turns the
                # result back (mxCellRenderer.getLabelBounds)
                cx, cy = x + w / 2.0, y + h / 2.0
                sx, sy, sw_, sh_ = self._swimlane_strip(c, cx - h / 2.0, cy - w / 2.0, h, w, rect)
                ncx, ncy = cx + (sy + sh_ / 2.0 - cy), cy - (sx + sw_ / 2.0 - cx)
                rect = (ncx - sh_ / 2.0, ncy - sw_ / 2.0, sh_, sw_)
            else:
                rect = self._swimlane_strip(c, x, y, w, h, rect)
        if st.get("horizontal") == "0":
            hx, hy = rect[0] + rect[2] / 2.0, rect[1] + rect[3] / 2.0
            rect = (hx - rect[3] / 2.0, hy - rect[2] / 2.0, rect[3], rect[2])
            rot = (hx, hy)
        grp = g
        if rot:
            grp = self._el(g, "g", transform="rotate(-90 %s %s)" % (_n(rot[0]), _n(rot[1])))
            self._xf.append((-90, rot[0], rot[1]))
        try:
            self._text_in(grp, c, lines, rect, html)
        finally:
            if rot:
                self._xf.pop()

    @staticmethod
    def _swimlane_strip(c, x, y, w, h, whole):
        """mxSwimlane.getLabelBounds: the label sits in the header strip, which direction and the
        flips move to the other side or turn upright; no header, no strip."""
        st = c.style
        title = max(0.0, _f(st.get("startSize"), 23))
        if title == 0 and st.get("fixedHeader") != "1":
            return whole
        d = st.get("direction")
        fh, fv = _js_is1(st, "flipH", 0), _js_is1(st, "flipV", 0)
        vertical = d in ("north", "south")
        horizontal_header = (st.get("horizontal") != "0") == (not vertical)
        far = d in ("south", "west")
        fh = (not horizontal_header) and fh != far
        fv = horizontal_header and fv != far
        if vertical:
            title = min(w, title)
            return ((x + w - title) if (fh or fv) else x, y, title, h)
        title = min(h, title)
        return (x, (y + h - title) if (fh or fv) else y, w, title)

    def _text_in(self, g, c, lines, rect, html, edge_width=None):
        """Lay out and draw a label in ``rect``. An edge label has no box: ``rect`` is the point it hangs
        from (zero size) and ``edge_width`` the width it wraps at (None: it does not wrap)."""
        st = c.style
        rx, ry, rw, rh = rect
        s = _f(st.get("spacing"), 2)
        sl, sr = _f(st.get("spacingLeft")), _f(st.get("spacingRight"))
        sT, sB = _f(st.get("spacingTop")), _f(st.get("spacingBottom"))
        # an edge label wraps only at a width it was given (never at its zero-size box)
        wrap = (edge_width is not None) if c.edge else (st.get("whiteSpace") == "wrap" if edge_width is None else True)
        align = st.get("align", "center")
        valign = st.get("verticalAlign", "middle")
        fixed = getattr(self, "_label_fixed_width", False)   # labelWidth: the box is the text's width
        lp, vlp = getattr(self, "_label_pos", ("center", "middle"))
        # rotateLabelBounds takes the spacing off the width only where the label is centred
        width = rw + 2 - (2 * s + sl + sr if lp == "center" and not fixed else 0)
        if edge_width is not None:
            width = edge_width
        laid = self._lay(lines, width if wrap else None, align)
        bw = max([ln["w"] for ln in laid] or [0])
        bh = sum(ln["h"] for ln in laid)
        if align == "left":
            left = rx + s + sl
        elif align == "right":
            left = rx + rw - s - sr - bw
        else:
            left = rx + rw / 2.0 + (sl - sr) / 2.0 - bw / 2.0
        # mxSvgCanvas2D.plainText: a clipped label is centred or bottom-aligned by the smaller of its
        # height and the box's, so text taller than the box starts at the box's top edge
        d_in = rh - (2 * s + sT + sB if vlp == "middle" else 0) + (1 if valign == "bottom" else 0)
        bh_v = min(bh, d_in) if st.get("overflow") == "hidden" and d_in > 0 and not c.edge else bh
        if valign == "top":
            top = ry + s + 5 + sT
        elif valign == "bottom":
            top = ry + rh - s - 1 - sB - bh_v
        else:
            top = ry + rh / 2.0 + (sT - sB) / 2.0 - bh_v / 2.0
        # an edge's label sits on the page colour unless the style says otherwise
        bgs = st.get("labelBackgroundColor")
        # "default" is the page colour (white in an export)
        bg = _colour8("#ffffff" if bgs == "default" else bgs, "#ffffff" if c.edge else None)
        bd = _colour8(st.get("labelBorderColor"), None)
        clip = None
        if st.get("overflow") == "hidden" and not c.edge:
            # mxCellRenderer.rotateLabelBounds, then mxSvgCanvas2D.plainText: the label bounds move to the
            # alignment's anchor and by the spacing (getSpacing), lose the spacing on the axes whose
            # label position is centred (not with labelWidth), and the clip is that box 2 px wider each side
            mx_ = {"left": 0.0, "right": -1.0}.get(align, -0.5)
            my_ = {"top": 0.0, "bottom": -1.0}.get(valign, -0.5)
            spx = {"left": s + sl, "right": -(s + sr)}.get(align, (sl - sr) / 2.0)
            spy = {"top": s + sT + 5, "bottom": -(s + sB) - 1}.get(valign, (sT - sB) / 2.0)
            ax, ay = rx - mx_ * rw + spx, ry - my_ * rh + spy
            wb = max(0.0, rw - (2 * s + sl + sr if lp == "center" and not fixed else 0.0))
            hb = max(0.0, rh - (2 * s + sT + sB if vlp == "middle" else 0.0))
            cx = ax - wb * {"left": 0.0, "right": 1.0}.get(align, 0.5)
            cy = ay - hb * {"top": 0.0, "bottom": 1.0}.get(valign, 0.5)
            clip = (cx - 2, cy - 2, wb + 4, hb + 4)
        self._emit(g, laid, left, top, bw, bh, bg, bd, c, clip)

    def _lay(self, lines, width, default_align):
        laid = []
        for ln in lines:
            align = ln.get("align") or default_align
            if not ln["runs"]:
                base = ln.get("size") or self._cur_base_size
                laid.append({"runs": [], "w": 0.0, "h": _LINE * base, "fs": base, "align": align})
                continue
            for pieces in _wrap_runs(ln["runs"], width):
                fs = max([p[1] for p in pieces] or [self._cur_base_size])
                laid.append({"runs": pieces, "align": align, "fs": fs,
                             "w": sum(_tw(p[0], p[1], p[2]) for p in pieces), "h": _LINE * fs})
        return laid

    def _emit(self, g, laid, left, top, bw, bh, bg, bd, c, clip=None):
        """Draw laid-out lines in a block whose top-left is (left, top). bg and bd are paints that
        may carry alpha (#rrggbbaa). ``clip`` (x, y, w, h) is overflow=hidden: draw.io clips the text
        with a clipPath; Word cannot be trusted with one, so a line that does not lie wholly inside
        is left out and one that is too wide loses the characters outside."""
        if not laid:
            return
        if clip is not None:
            laid = self._clip_lines(laid, left, top, bw, clip)
        g = self._el(g, "g")
        bx, by, bwid, bhgt = left - 1, top, bw + 2, bh
        if clip is not None:
            x0, y0 = max(bx, clip[0]), max(by, clip[1])
            x1, y1 = min(bx + bwid, clip[0] + clip[2]), min(by + bhgt, clip[1] + clip[3])
            bx, by, bwid, bhgt = x0, y0, max(0.0, x1 - x0), max(0.0, y1 - y0)
            if bwid > 0 and bhgt > 0:       # only what is visible counts towards the picture's size
                self._extend(bx, by, bwid, bhgt)
        else:
            self._extend(left, top, bw, bh)
        for paint, kind in ((bg, "bg"), (bd, "bd")):
            if not paint or bwid <= 0 or bhgt <= 0:
                continue
            col, op = _text_paint(paint)
            at = dict(x=bx, y=by, width=bwid, height=bhgt)
            if kind == "bg":
                at.update(fill=col, stroke="none")
                if op is not None:
                    at["fill-opacity"] = _n(op)
            else:
                at.update(fill="none", stroke=col)
                if op is not None:
                    at["stroke-opacity"] = _n(op)
            self._el(g, "rect", **at)
        face = self._face(c)
        yy = top
        for ln in laid:
            if ln["runs"] and not ln.get("skip"):
                w = ln["w"]
                if ln["align"] == "left":
                    tx, anchor = left, "start"
                elif ln["align"] == "right":
                    tx, anchor = left + bw, "end"
                else:
                    tx, anchor = left + bw / 2.0, "middle"
                base_y = yy + _BASE * ln["fs"]
                self._text(g, ln["runs"], tx, base_y, anchor, face)
            yy += ln["h"]

    @staticmethod
    def _trim_runs(runs, drop_front, drop_back):
        """The runs with characters taken off the front and back until the dropped widths are reached."""
        runs = [list(r) for r in runs]
        for front in (True, False):
            need = drop_front if front else drop_back
            while need > 0 and runs:
                r = runs[0] if front else runs[-1]
                if not r[0]:
                    runs.pop(0 if front else -1)
                    continue
                ch = r[0][0] if front else r[0][-1]
                cw = _tw(ch, r[1], r[2])
                if cw > need + 0.01:        # a character only partly outside stays (draw.io shows its part)
                    break
                need -= cw
                r[0] = r[0][1:] if front else r[0][:-1]
        return [tuple(r) for r in runs if r[0]]

    def _clip_lines(self, laid, left, top, bw, clip):
        cx, cy, cw, ch = clip
        out, yy = [], top
        for ln in laid:
            ln = dict(ln)
            if ln["runs"]:
                if yy < cy - 0.6 or yy + round(ln["h"]) > cy + ch + 0.6:      # draw.io rounds the line to whole pixels
                    ln["skip"] = True
                else:
                    w = ln["w"]
                    x0 = left if ln["align"] == "left" else left + bw - w if ln["align"] == "right" \
                        else left + (bw - w) / 2.0
                    over_l, over_r = max(0.0, cx - x0), max(0.0, x0 + w - (cx + cw))
                    if over_l or over_r:
                        ln["runs"] = self._trim_runs(ln["runs"], over_l, over_r)
                        ln["w"] = sum(_tw(r[0], r[1], r[2]) for r in ln["runs"])
                        # the block keeps its width; a line that changed keeps its alignment
            yy += ln["h"]
            out.append(ln)
        return out

    def _face(self, c):
        return _family(c.style.get("fontFamily"))

    def _text(self, g, runs, x, y, anchor, face):
        def attrs(r):
            fill, fop = _text_paint(r[5])
            a = {"font-size": _n(r[1]), "fill": fill,
                 "font-weight": "bold" if r[2] else "normal",
                 "font-style": "italic" if r[3] else "normal",
                 "text-decoration": "underline" if r[4] else "none"}
            if fop is not None:
                a["fill-opacity"] = _n(fop)
            if len(r) > 6 and r[6]:
                a["font-family"] = _family(r[6])
            return a
        first = attrs(runs[0])
        same = all(attrs(r) == first for r in runs)
        head = {"text-anchor": anchor, "font-family": face}
        if same:   # one style: on the <text> itself, defaults left out
            head.update((k, v) for k, v in first.items()
                        if v not in ("normal", "none"))
        else:      # mixed: the <text> is neutral and every run states all it needs
            head.update({"font-size": first["font-size"], "fill": first["fill"],
                         "font-weight": "normal", "font-style": "normal"})
        t = self._el(g, "text", x=x, y=y, **head)
        if same:
            t.text = "".join(r[0] for r in runs)
        else:
            for r in runs:
                ts = ET.SubElement(t, "tspan")
                for k, v in attrs(r).items():
                    ts.set(k, v)
                ts.text = r[0]

    # -- edges ---------------------------------------------------------------------------------
    @staticmethod
    def _side(fx, fy):
        if fy <= 0.001:
            return "T"
        if fy >= 0.999:
            return "B"
        if fx <= 0.001:
            return "L"
        if fx >= 0.999:
            return "R"
        return None

    def _visible(self, cid):
        """mxGraphView.getVisibleTerminal: an end inside a collapsed (or hidden) container is the
        outermost such container, which is what the edge is drawn to."""
        c = self.cells.get(cid) if cid else None
        best, seen = c, 0
        while c is not None and seen < 10000:
            # isCellVisible(best) || isCellCollapsed(terminal): the SELECTED terminal's own flag, then
            # each ancestor's collapsed flag
            if not best.visible or c.collapsed:
                best = c
            c = self.cells.get(c.parent)
            seen += 1
        return best.id if best is not None and best.vertex else (cid if best is None else None)

    def _shown(self, c):
        """A cell has a state in draw.io only when it and every ancestor are visible."""
        seen = 0
        while c is not None and seen < 10000:
            if not c.visible:
                return False
            c = self.cells.get(c.parent)
            seen += 1
        return True

    def _terminal(self, cid):
        cid = self._visible(cid)
        c = self.cells.get(cid) if cid else None
        return c if c is not None and c.vertex and self._shown(c) else None

    def _perimeter(self, c, tx, ty):
        """Where the ray from the centre of c towards (tx,ty) leaves c."""
        x, y, w, h = self.box(c)
        cx, cy = x + w / 2.0, y + h / 2.0
        dx, dy = tx - cx, ty - cy
        if abs(dx) < 1e-9 and abs(dy) < 1e-9:
            return cx, cy
        shape = self._shape_of(c)
        if shape == "ellipse":
            a, b = w / 2.0 or 1.0, h / 2.0 or 1.0
            k = 1.0 / math.sqrt((dx / a) ** 2 + (dy / b) ** 2)
        elif shape == "rhombus":
            k = 1.0 / (abs(dx) / (w / 2.0 or 1.0) + abs(dy) / (h / 2.0 or 1.0))
        else:
            kx = (w / 2.0) / abs(dx) if dx else float("inf")
            ky = (h / 2.0) / abs(dy) if dy else float("inf")
            k = min(kx, ky)
        return cx + dx * k, cy + dy * k

    def _port(self, c, fx, fy):
        x, y, w, h = self.box(c)
        d = c.style.get("direction", "east")
        if d == "south":
            fx, fy = 1 - fy, fx
        elif d == "north":
            fx, fy = fy, 1 - fx
        elif d == "west":
            fx, fy = 1 - fx, 1 - fy
        return (x + fx * w, y + fy * h), self._side(fx, fy)

    @staticmethod
    def _ortho(pts, first):
        """Make a polyline right-angled: an elbow wherever two points are not aligned."""
        out, direction = [pts[0]], first
        for p in pts[1:]:
            a = out[-1]
            if abs(a[0] - p[0]) > 0.5 and abs(a[1] - p[1]) > 0.5:
                out.append((a[0], p[1]) if direction == "v" else (p[0], a[1]))
                direction = "h" if direction == "v" else "v"
            elif abs(a[0] - p[0]) > 0.5:
                direction = "v"
            elif abs(a[1] - p[1]) > 0.5:
                direction = "h"
            out.append(p)
        return out

    def _port_cell(self, port):
        """mxGraphView.getTerminalPort: the cell a sourcePort/targetPort names, when it has a state
        (a visible vertex with no collapsed or hidden ancestor); otherwise None."""
        c = self.cells.get(port) if port else None
        if c is None or not c.vertex:
            return None
        return c if self._visible(port) == port and self._shown(c) else None

    def _rstate(self, cid, port=None):
        """An end of an edge as draw.io's routers see it (position, size, style), or None."""
        t = (self._port_cell(port) if cid else None) or (self.cells.get(self._visible(cid)) if cid else None)
        if t is None or not t.vertex or not self._shown(t):
            return None
        x, y, w, h = self.box(t)
        cs = _sty(t.mx.get("style"))
        cs["__first"] = (t.mx.get("style") or "").split(";")[0]
        r = _RS(x, y, w, h, cs)
        if t.rel:
            r.relx = t.x        # a relative geometry: the fraction along its parent
        return r

    def _drawn_edge(self, c):
        """Whether the edge has a state to draw: a route of two points or more."""
        try:
            return len(self._route(c)) >= 2
        except Exception:  # noqa: BLE001
            return False

    def _route(self, c):
        """The points the edge is drawn through (memoised: a cell's route never changes)."""
        memo = self.__dict__.setdefault("_routes", {})
        if c.id not in memo:
            memo[c.id] = self._route_now(c)
        return memo[c.id]

    def _route_now(self, c):
        """The points the edge is drawn through: draw.io's own routing (its terminal points, port
        constraints and edge-style routers, ported from its source), or our simple reading of it
        for what the port leaves out (a box joined to itself, loose ends...)."""
        # mxGraphView.updateEdgeState: an end that names a cell with no state (hidden) clears the whole
        # edge, stored terminal points or not; an end that names nothing keeps its point
        for ref in (c.src, c.tgt):
            r = self.cells.get(ref) if ref else None
            if r is not None and r.vertex and self._terminal(ref) is None:
                return []
        try:
            ox, oy = self._origin(c)
            term = {}
            if c.sp is not None:
                term["sourcePoint"] = (c.sp[0] + ox, c.sp[1] + oy)
            if c.tp is not None:
                term["targetPoint"] = (c.tp[0] + ox, c.tp[1] + oy)
            sty0 = _sty(c.mx.get("style"))
            S = self._rstate(c.src, sty0.get("sourcePort"))
            T = self._rstate(c.tgt, sty0.get("targetPort"))
            S0, T0 = self._rstate(c.src), self._rstate(c.tgt)
            same = bool(c.src) and self._visible(c.src) == self._visible(c.tgt) and S0 is not None
            out = _dio_path(_sty(c.mx.get("style")), S, T,
                            [(px + ox, py + oy) for px, py in c.pts], term, S0, T0, same)
            if len(out) >= 2 and all(math.isfinite(a) and math.isfinite(b) for a, b in out):
                return out
        except (NotImplementedError, KeyError, ValueError, ZeroDivisionError, IndexError,
                TypeError):
            pass
        return self._route_old(c)

    def _route_old(self, c):
        """The points the edge is drawn through, read simply (used where the port stops)."""
        st = c.style
        ox, oy = self._origin(c)
        wps = [(px + ox, py + oy) for px, py in c.pts]
        s, t = self._terminal(c.src), self._terminal(c.tgt)
        style = st.get("edgeStyle", "")
        ortho = style in ("orthogonalEdgeStyle", "elbowEdgeStyle", "entityRelationEdgeStyle") \
            or bool(st.get("elbow"))
        sp = tp = None
        ssd = tsd = None
        if s is not None and st.get("exitX") is not None:
            sp, ssd = self._port(s, _f(st.get("exitX")), _f(st.get("exitY")))
        if t is not None and st.get("entryX") is not None:
            tp, tsd = self._port(t, _f(st.get("entryX")), _f(st.get("entryY")))
        if s is None and c.sp is not None:
            sp = (c.sp[0] + ox, c.sp[1] + oy)
        if t is None and c.tp is not None:
            tp = (c.tp[0] + ox, c.tp[1] + oy)
        # no ports given: face the other end
        if sp is None and s is not None:
            toward = wps[0] if wps else (self._centre(t) if t is not None else (tp or None))
            if ortho and toward is not None:
                sp, ssd = self._facing(s, toward, wps, t)
            elif toward is not None:
                sp = self._perimeter(s, *toward)
        if tp is None and t is not None:
            toward = wps[-1] if wps else (sp or (self._centre(s) if s is not None else None))
            if ortho and toward is not None:
                tp, tsd = self._facing(t, toward, wps, s, True)
            elif toward is not None:
                tp = self._perimeter(t, *toward)
        if s is not None and s is t and _rt_loop_enabled(
                _sty(c.mx.get("style")), wps, True) and sp is None and tp is None:
            return self._loop(s, c, wps)
        if sp is None or tp is None:
            return []
        pts = [sp] + wps + [tp]
        if ortho and not wps and ssd and tsd:     # facing sides: elbow half way between
            if ssd in ("T", "B") and tsd in ("T", "B") and abs(sp[0] - tp[0]) > 0.5:
                my = (sp[1] + tp[1]) / 2.0
                pts = [sp, (sp[0], my), (tp[0], my), tp]
            elif ssd in ("L", "R") and tsd in ("L", "R") and abs(sp[1] - tp[1]) > 0.5:
                mx = (sp[0] + tp[0]) / 2.0
                pts = [sp, (mx, sp[1]), (mx, tp[1]), tp]
        if ortho:
            first = "v" if ssd in ("T", "B") else "h" if ssd in ("L", "R") else None
            if first is None:
                first = "h" if (len(pts) > 1 and abs(pts[1][1] - pts[0][1]) < 0.5) else "v"
            pts = self._ortho(pts, first)
        out = [pts[0]]
        for p in pts[1:]:
            if abs(p[0] - out[-1][0]) > 0.01 or abs(p[1] - out[-1][1]) > 0.01:
                out.append(p)
        return out

    def _loop(self, s, c, wps):
        """The loop router (mxEdgeStyle.Loop) for a box joined to itself, its ends where the loop's
        first and last point meet the terminal's own outline (not a rectangle's, whatever the shape)."""
        x, y, w, h = self.box(s)
        r = _RS(x, y, w, h, _sty(s.mx.get("style")))
        pts = []
        _rt_loop(_sty(c.mx.get("style")), r, r, wps, pts, [None, None])
        if len(pts) < 2:
            return []
        return [self._perimeter(s, *pts[0])] + pts + [self._perimeter(s, *pts[-1])]

    def _centre(self, c):
        x, y, w, h = self.box(c)
        return x + w / 2.0, y + h / 2.0

    def _facing(self, c, toward, wps, other, is_target=False):
        """The side centre of c that faces `toward`, for a right-angled edge."""
        x, y, w, h = self.box(c)
        tx, ty = toward
        if wps:  # a waypoint decides: leave towards it along the dominant axis
            if y + h < ty - 0.5 or ty < y - 0.5:
                side = "B" if ty > y + h else "T"
            else:
                side = "R" if tx > x + w else "L"
        elif other is not None:
            ox_, oy_, ow, oh = self.box(other)
            gx = max(ox_ - (x + w), x - (ox_ + ow))
            gy = max(oy_ - (y + h), y - (oy_ + oh))
            if gy >= 0 and (gy >= gx or gx < 0):
                side = "B" if oy_ + oh / 2.0 > y + h / 2.0 else "T"
            else:
                side = "R" if ox_ + ow / 2.0 > x + w / 2.0 else "L"
        else:
            side = "B" if ty > y + h else "T" if ty < y else "R" if tx > x + w else "L"
        if side in ("T", "B"):
            px = x + w / 2.0
            if other is not None and not wps:
                ox_, _, ow, _ = self.box(other)
                px = x + w / 2.0
            return (px, y if side == "T" else y + h), side
        return (x if side == "L" else x + w, y + h / 2.0), side

    def _edge(self, parent, c):
        st = c.style
        pts = self._route(c)
        if len(pts) < 2:
            return
        sw = _f(st.get("strokeWidth"), 1.0)
        stroke, sa = _colour_a(st.get("strokeColor"), "#000000")
        g = self._el(parent, "g")
        # draw.io's canvas multiplies opacity into fill and stroke alpha; strokeOpacity and the
        # colour's own alpha only touch the stroke. Each primitive carries its own, so no group
        # opacity (which would also darken where the line and its head overlap).
        op = min(max(_f(st.get("opacity"), 100), 0.0), 100.0) / 100.0
        if st.get("opacityGroup") == "1" and op < 1.0:
            # opacityGroup=1: line and heads are one layer, dimmed as a whole
            g = self._el(g, "g", opacity=_n(op))
            op = 1.0
        so = op * min(max(_f(st.get("strokeOpacity"), 100), 0.0), 100.0) / 100.0 * (sa if sa is not None else 1.0)
        # a filled head is painted in the stroke colour, with the fill alpha (fillOpacity) as its alpha
        fo = op * min(max(_f(st.get("fillOpacity"), 100), 0.0), 100.0) / 100.0 * (sa if sa is not None else 1.0)
        clean = [list(pts[0])]
        for p in pts[1:]:
            if abs(p[0] - clean[-1][0]) > 0.01 or abs(p[1] - clean[-1][1]) > 0.01:
                clean.append(list(p))
        line = clean if len(clean) >= 2 else [list(p) for p in pts]
        half = max(0.0, sw) / 2.0 if stroke else 0.0
        for px, py in line:
            self._extend(px - half, py - half, 2 * half, 2 * half)
        if stroke:
            ea, sa = st.get("endArrow", "classic"), st.get("startArrow", "none")
            es, ss = _f(st.get("endSize"), 6.0), _f(st.get("startSize"), 6.0)
            ef, sf = st.get("endFill", "1") != "0", st.get("startFill", "1") != "0"

            def unit(p, q):
                dx, dy = q[0] - p[0], q[1] - p[1]
                d = math.hypot(dx, dy) or 1.0
                return (dx / d, dy / d)

            def shorten(i, j, amount):
                if amount <= 0:
                    return
                dx, dy = line[j][0] - line[i][0], line[j][1] - line[i][1]
                d = math.hypot(dx, dy)
                if d > 0:       # draw.io moves the end back along the last piece however short it is
                    line[i] = [line[i][0] + dx / d * amount, line[i][1] + dy / d * amount]
            tip_e, tip_s = tuple(line[-1]), tuple(line[0])
            eg = self._el(g, "g", transform="translate(-0.5,-0.5)" if round(sw) % 2 == 0 else None)
            body = self._el(eg, "path", fill="none", stroke=stroke, stroke_width=None if sw == 1 else sw,
                            stroke_opacity=_n(so) if so < 1.0 else None,
                            stroke_dasharray=_sv_dash(st, sw), stroke_miterlimit=10)
            heads = self._el(eg, "g")
            # draw.io paints the start marker before the end marker
            cs = _sv_head(None, heads, sa, sf, ss, sw, tip_s, unit(line[0], line[1]), stroke, True,
                          _colour(st.get("fillColor"), None))
            ce = _sv_head(None, heads, ea, ef, es, sw, tip_e, unit(line[-1], line[-2]), stroke, False,
                          _colour(st.get("fillColor"), None))
            for hd in heads.iter():
                bb = _el_box(hd)
                if bb:      # an arrowhead can reach far beyond the line's points
                    g2 = sw / 2.0
                    self._extend(bb[0] - g2, bb[1] - g2, bb[2] - bb[0] + sw, bb[3] - bb[1] + sw)
                if hd.get("stroke", "none") != "none" and so < 1.0:
                    hd.set("stroke-opacity", _n(so))
                if hd.get("fill", "none") != "none" and fo < 1.0:
                    hd.set("fill-opacity", _n(fo))
            shorten(len(line) - 1, len(line) - 2, ce)
            shorten(0, 1, cs)
            hop = _f(st.get("jumpSize"), 6) / 2.0 if st.get("jumpStyle") == "arc" else 0.0
            if st.get("curved") == "1":
                body.set("d", _curved_path(line))
            elif st.get("rounded", "1") == "1" or hop:
                # draw.io's stylesheet gives every edge rounded=1 (styles/default.xml, defaultEdge),
                # so an edge without the key is drawn rounded, not sharp
                arc = _f(st.get("arcSize"), 20) / 2.0 if st.get("rounded", "1") == "1" else 0.0
                body.set("d", self._line_d([tuple(p) for p in line], arc, hop) if hop
                         else _sv_rounded_path(line, arc))
            else:
                body.set("d", "M " + " L ".join("%s %s" % (_fx(x), _fx(y)) for x, y in line))
            if not len(heads):
                eg.remove(heads)
        self.edge_paths.append(pts)
        self._index_edge(pts)
        if c.value != "" and st.get("noLabel") != "1":
            self._edge_label(parent, c, pts)

    def _line_d(self, pts, r, hop):
        """Path data for the polyline: rounded corners, hops over earlier lines."""
        n = len(pts)
        # corner cuts
        cut = [0.0] * n
        for i in range(1, n - 1):
            d1 = math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
            d2 = math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
            cut[i] = min(r, d1 / 2.0, d2 / 2.0) if r > 0 else 0.0
        d = "M%s,%s" % (_n(pts[0][0]), _n(pts[0][1]))
        for i in range(n - 1):
            a, b = pts[i], pts[i + 1]
            dl = math.hypot(b[0] - a[0], b[1] - a[1])
            if dl < 0.01:
                continue
            ux, uy = (b[0] - a[0]) / dl, (b[1] - a[1]) / dl
            s0, s1 = cut[i], dl - cut[i + 1]
            if hop > 0 and (abs(ux) < 1e-3 or abs(uy) < 1e-3):
                for pos in self._crossings(a, b, ux, uy, s0, s1, hop):
                    p0 = (a[0] + ux * (pos - hop), a[1] + uy * (pos - hop))
                    p1 = (a[0] + ux * (pos + hop), a[1] + uy * (pos + hop))
                    k = hop * 1.3
                    if abs(uy) < 1e-3:     # horizontal: the hop goes up
                        c1, c2 = (p0[0], p0[1] - k), (p1[0], p1[1] - k)
                    else:                  # vertical: the hop goes right
                        c1, c2 = (p0[0] + k, p0[1]), (p1[0] + k, p1[1])
                    d += "L%s,%sC%s,%s %s,%s %s,%s" % tuple(_n(v) for v in (
                        p0[0], p0[1], c1[0], c1[1], c2[0], c2[1], p1[0], p1[1]))
            e = (a[0] + ux * s1, a[1] + uy * s1)
            d += "L%s,%s" % (_n(e[0]), _n(e[1]))
            if i + 1 < n - 1 and cut[i + 1] > 0:
                nx_, ny_ = pts[i + 2][0] - b[0], pts[i + 2][1] - b[1]
                nl = math.hypot(nx_, ny_) or 1.0
                q = (b[0] + nx_ / nl * cut[i + 1], b[1] + ny_ / nl * cut[i + 1])
                d += "Q%s,%s %s,%s" % (_n(b[0]), _n(b[1]), _n(q[0]), _n(q[1]))
        return d

    def _index_edge(self, pts):
        """Keep the straight pieces of a drawn edge in two sorted lists, so a later edge finds the
        ones it crosses without looking at all of them."""
        for p, q in zip(pts, pts[1:]):
            if abs(p[0] - q[0]) <= 0.01:
                bisect.insort(self._vsegs, (p[0], min(p[1], q[1]), max(p[1], q[1])))
            if abs(p[1] - q[1]) <= 0.01:
                bisect.insort(self._hsegs, (p[1], min(p[0], q[0]), max(p[0], q[0])))

    def _crossings(self, a, b, ux, uy, s0, s1, hop):
        found = []
        lo, hi = s0 + hop, s1 - hop
        if hi <= lo:
            return found
        horizontal = abs(ux) > 0.5          # then look for vertical pieces, and the other way round
        index, o, along = (self._vsegs, a[1], a[0]) if horizontal else (self._hsegs, a[0], a[1])
        u = ux if horizontal else uy
        k0, k1 = (along + lo, along + hi) if u > 0 else (along - hi, along - lo)
        i = bisect.bisect_right(index, (k0, float("inf"), float("inf")))
        j = bisect.bisect_left(index, (k1, float("-inf"), float("-inf")))
        for key, c0, c1 in index[i:j]:
            if c0 + 0.01 < o < c1 - 0.01:
                found.append((key - along) * u)
        found.sort()
        out = []
        for pos in found:
            if not out or pos - out[-1] > 2 * hop:
                out.append(pos)
        return out

    @staticmethod
    def _marker(kind, line, at_end, size, sw, filled):
        """Shorten the line for an arrowhead and describe the head (draw.io's formulas)."""
        pe = line[-1] if at_end else line[0]
        pn = line[-2] if at_end else line[1]
        dl = math.hypot(pe[0] - pn[0], pe[1] - pn[1]) or 1.0
        ux, uy = (pe[0] - pn[0]) / dl, (pe[1] - pn[1]) / dl
        if kind in ("block", "blockThin", "classic", "classicThin", "default", "triangle"):
            wf = 3.0 if kind.endswith("Thin") else 2.0
            classic = kind.startswith("classic") or kind == "default"
            ex, ey = ux * sw * 1.118, uy * sw * 1.118
            vx, vy = ux * (size + sw), uy * (size + sw)
            pt = (pe[0] - ex, pe[1] - ey)
            f = 0.75 if classic else 1.0
            new = (pe[0] - vx * f - ex, pe[1] - vy * f - ey)
            poly = [pt, (pt[0] - vx - vy / wf, pt[1] - vy + vx / wf)]
            if classic:
                poly.append((pt[0] - vx * 0.75, pt[1] - vy * 0.75))
            poly.append((pt[0] + vy / wf - vx, pt[1] - vy - vx / wf))
            data = ("poly", poly, filled)
        elif kind in ("open", "openThin"):
            wf = 3.0 if kind == "openThin" else 2.0
            ex, ey = ux * sw * 1.118, uy * sw * 1.118
            vx, vy = ux * (size + sw), uy * (size + sw)
            pt = (pe[0] - ex, pe[1] - ey)
            new = (pe[0] - 2 * ex, pe[1] - 2 * ey)
            data = ("open", [(pt[0] - vx - vy / wf, pt[1] - vy + vx / wf), pt,
                             (pt[0] + vy / wf - vx, pt[1] - vy - vx / wf)], False)
        elif kind in ("oval", "circle", "circlePlus"):
            a = size / 2.0
            new = (pe[0] - ux * a, pe[1] - uy * a)
            data = ("oval", [(pe[0], pe[1])], filled, a)
        elif kind in ("diamond", "diamondThin"):
            thin = kind == "diamondThin"
            swf, tk = (0.9862, 3.4) if thin else (0.7071, 2.0)
            ex, ey = ux * sw * swf, uy * sw * swf
            vx, vy = ux * (size + sw), uy * (size + sw)
            pt = (pe[0] - ex, pe[1] - ey)
            new = (pe[0] - vx - ex, pe[1] - vy - ey)
            data = ("poly", [pt, (pt[0] - vx / 2 - vy / tk, pt[1] + vx / tk - vy / 2),
                             (pt[0] - vx, pt[1] - vy),
                             (pt[0] - vx / 2 + vy / tk, pt[1] - vy / 2 - vx / tk)], filled)
        elif kind == "dash":
            nx_, ny_ = ux * (size + sw + 1), uy * (size + sw + 1)
            new = pe
            data = ("open", [(pe[0] - nx_ / 2 - ny_ / 2, pe[1] - ny_ / 2 + nx_ / 2),
                             (pe[0] + ny_ / 2 - 3 * nx_ / 2, pe[1] - 3 * ny_ / 2 - nx_ / 2)],
                    False)
        else:  # unknown heads: a classic one
            return _Page._marker("classic", line, at_end, size, sw, filled)
        line = list(line)
        if at_end:
            line[-1] = new
        else:
            line[0] = new
        return line, (data[0], data)

    def _draw_marker(self, g, kind, data, stroke, sw):
        pts = data[1]
        for px, py in pts:
            self._extend(px, py)
        extra = {"stroke-width": _n(sw)} if sw != 1 else {}
        if kind == "poly":
            self._el(g, "polygon", points=self._pts(pts), fill=stroke if data[2] else "none",
                     stroke=stroke, **extra)
        elif kind == "open":
            self._el(g, "polyline", points=self._pts(pts), fill="none", stroke=stroke, **extra)
        elif kind == "oval":
            a = data[3]
            self._el(g, "ellipse", cx=pts[0][0], cy=pts[0][1], rx=a, ry=a,
                     fill=stroke if data[2] else "none", stroke=stroke, **extra)

    @staticmethod
    def _label_point(pts, gx, gy, relative, off):
        """Where draw.io puts the label of a line, as mxGraphView.updateEdgeLabelOffset / getPoint do.
        A non-relative geometry: the middle of the first and last point, plus the offset. A relative
        one: the distance round((gx / 2 + .5) * length) along the line, where the segment is the first
        whose cumulative length (rounded) is above it (a label at a bend takes the segment after it),
        then gy to its left side (the normal of that segment) plus the offset."""
        if not relative:
            a, b = pts[0], pts[-1]
            return (a[0] + (b[0] - a[0]) / 2.0 + off[0], a[1] + (b[1] - a[1]) / 2.0 + off[1])
        segs = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:])]
        if not segs:
            return (pts[0][0] + off[0], pts[0][1] + off[1])
        cum = [0.0]
        for sg in segs:
            cum.append(cum[-1] + sg)
        rnd = lambda v: math.floor(v + 0.5)             # JavaScript's Math.round
        dist = rnd((gx / 2.0 + 0.5) * cum[-1])
        lo, hi = 1, len(pts) - 1
        while lo < hi:
            mid = (lo + hi) >> 1
            if dist >= rnd(cum[mid]):
                lo = mid + 1
            else:
                hi = mid
        seg = segs[lo - 1]
        f = 0.0 if seg == 0 else (dist - cum[lo - 1]) / seg
        a, b = pts[lo - 1], pts[lo]
        bx, by = b[0] - a[0], b[1] - a[1]
        nx, ny = (0.0, 0.0) if seg == 0 else (by / seg, -bx / seg)
        return (a[0] + bx * f + nx * gy + off[0], a[1] + by * f + ny * gy + off[1])

    def _label_centre(self, c, pts):
        """Where an edge's label is centred: where the caller asked for it (``label_at``), else
        where draw.io puts it, on the line."""
        if c.id in self.label_at:
            return self.label_at[c.id]
        if c.id in self.label_baseline_at:
            x, y = self.label_baseline_at[c.id]
            laid = self._lay(self._lines(c, self._base(c, 11)), self._edge_label_width(c), "center")
            if laid:
                return (x, y - _BASE * laid[0]["fs"] + sum(ln["h"] for ln in laid) / 2.0)
            return (x, y)
        return self._label_point(pts, c.x, c.y, c.geo is None or c.rel, c.off)

    def _edge_label_width(self, c):
        """The width an edge label wraps at, or None when it does not wrap. mxCellRenderer.getLabelBounds
        gives an edge's label the geometry's width (never negative), replaced by labelWidth when the
        style has one, and no spacing comes off it (rotateLabelBounds is skipped for edges); the text
        then wraps at that width plus 2. With neither set that is 2 px, as draw.io's export has it:
        the label breaks between every word."""
        if c.style.get("whiteSpace") != "wrap":
            return None
        w = c.wd
        lw = c.style.get("labelWidth")
        if lw not in (None, ""):
            w = _f(lw, 0.0)
        return (max(0.0, w) if w == w else 0.0) + 2

    def edge_geometry(self, cid):
        """(points, label box or None) of an edge as the picture draws it."""
        c = self.cells[cid]
        pts = self._route(c)
        box = None
        base = self._base(c, 11)
        self._cur_base_size = base["size"]
        lines = self._lines(c, base)
        if lines and pts:
            lx, ly = self._label_centre(c, pts)
            laid = self._lay(lines, self._edge_label_width(c), "center")
            bw = max([ln["w"] for ln in laid] or [0])
            bh = sum(ln["h"] for ln in laid)
            box = (lx - bw / 2.0, ly - bh / 2.0, bw, bh)
        return pts, box

    def _edge_label(self, g, c, pts):
        st = c.style
        base = self._base(c, 11)
        self._cur_base_size = base["size"]
        lines = self._lines(c, base)
        if not lines:
            return
        g = self._text_group(g, c)
        lx, ly = self._label_centre(c, pts)
        width = self._edge_label_width(c)
        self._label_fixed_width = False
        self._label_pos = ("center", "middle")
        self._text_in(g, c, lines, (lx, ly, 0.0, 0.0), st.get("html") == "1", edge_width=width)



_flt = _f


# --- the public entry point ---------------------------------------------------------------------



def _model_of(mxfile: ET.Element) -> ET.Element:
    """The ``mxGraphModel`` of the first page of an ``mxfile`` (or the model itself)."""
    if mxfile.tag == "mxGraphModel":
        return mxfile
    model = mxfile.find(".//mxGraphModel")
    if model is None:
        raise ValueError("no mxGraphModel in the mxfile (a compressed page is not read)")
    return model


def render(mxfile: ET.Element, *, margin: float = 20.0, background: str | None = "#ffffff",
           editable: bool = True, label_at: dict | None = None,
           label_baseline_at: dict | None = None) -> bytes:
    """The first page of ``mxfile`` painted as SVG, from the cells' own styles.

    With ``editable`` the root's ``content`` attribute carries the whole ``mxfile``,
    which is draw.io's convention for an editable SVG. ``label_at`` maps an edge id to the point its
    label is centred on in the picture (the file itself places a label on the line); ``label_baseline_at``
    maps an edge id to (middle x, first baseline) instead, which is what the builder's ``label_at`` means.
    """
    page = _Page(_model_of(mxfile), margin=margin, background=background, label_at=label_at,
                 label_baseline_at=label_baseline_at)
    svg = page.render()
    if editable:
        svg.set("content", ET.tostring(mxfile, encoding="unicode"))
    return (b'<?xml version="1.0" encoding="UTF-8"?>\n'
            + ET.tostring(svg, encoding="utf-8", xml_declaration=False))
