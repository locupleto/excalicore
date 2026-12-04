"""The renderer against draw.io's own export.

``corpus/drawio/refs/<name>.drawio`` is a model; ``<name>.ref.svg`` is what the draw.io desktop app
exported for it (``tools/gen_corpus_drawio_refs.py``). Neither was written by ``drawio_svg``. Each
case renders the model here and compares the two as drawings: every painted primitive of the export
(path, rect, ellipse, polygon, polyline) must have one of ours whose OUTLINE, sampled every quarter
pixel, lies within OUTLINE_TOL of it both ways (so a triangle is not a rectangle and a rounded corner
is not a square one, whatever element draws it), with the same fill, stroke, stroke width, dash and
opacities, and in the same painting order. Text is compared on its own, from plain-text labels:
string, anchor, size, colour and position.

Allowances are named: a case lists the exact reference primitives it knows we draw differently, by
index and reason; anything else unmatched fails.
"""

from __future__ import annotations

import math
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from excalicore import drawio_svg
from excalicore.drawio_svg import _BASE, _LINE

REFS = Path(__file__).resolve().parents[2] / "corpus" / "drawio" / "refs"
NS = "{http://www.w3.org/2000/svg}"
OUTLINE_TOL = 0.3        # px between sampled outlines (draw.io rounds to 2 decimals)
STEP = 0.25              # px between outline samples
TEXT_TOL = 2.5           # px: a browser places a baseline within a pixel or two of ours


# --- reading an SVG as a list of painted primitives -------------------------------------------


def _compose(a, b):
    return [a[0] * b[0] + a[2] * b[1], a[1] * b[0] + a[3] * b[1],
            a[0] * b[2] + a[2] * b[3], a[1] * b[2] + a[3] * b[3],
            a[0] * b[4] + a[2] * b[5] + a[4], a[1] * b[4] + a[3] * b[5] + a[5]]


def _mat(tf: str | None):
    m = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", tf or ""):
        v = [float(t) for t in re.split(r"[\s,]+", args.strip()) if t]
        if name == "translate":
            t = [1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0.0]
        elif name == "scale":
            t = [v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0]
        elif name == "rotate":
            a = math.radians(v[0])
            c, s = math.cos(a), math.sin(a)
            cx, cy = (v[1], v[2]) if len(v) >= 3 else (0.0, 0.0)
            t = [c, s, -s, c, cx - c * cx + s * cy, cy - s * cx - c * cy]
        elif name == "matrix":
            t = v
        else:
            continue
        m = _compose(m, t)
    return m


def _apply(m, p):
    return (m[0] * p[0] + m[2] * p[1] + m[4], m[1] * p[0] + m[3] * p[1] + m[5])


def _densify(pts, closed):
    """Points every STEP along the polyline."""
    out = []
    seq = list(pts) + ([pts[0]] if closed and pts else [])
    for p, q in zip(seq, seq[1:]):
        d = math.hypot(q[0] - p[0], q[1] - p[1])
        n = max(1, int(math.ceil(d / STEP)))
        for i in range(n):
            t = i / n
            out.append((p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))
    if seq:
        out.append(seq[-1])
    return out


def _arc_points(p0, rx, ry, rot, large, sweep, p1):
    """SVG elliptical arc endpoint form to a polyline (the radii corrected as the spec demands)."""
    x1, y1 = p0
    x2, y2 = p1
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0 or (x1 == x2 and y1 == y2):
        return [p0, p1]
    phi = math.radians(rot)
    cp, sp = math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2.0, (y1 - y2) / 2.0
    x1p, y1p = cp * dx + sp * dy, -sp * dx + cp * dy
    lam = (x1p / rx) ** 2 + (y1p / ry) ** 2
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    co = math.sqrt(max(0.0, num / den)) if den else 0.0
    if bool(large) == bool(sweep):
        co = -co
    cxp, cyp = co * rx * y1p / ry, -co * ry * x1p / rx
    cx = cp * cxp - sp * cyp + (x1 + x2) / 2.0
    cy = sp * cxp + cp * cyp + (y1 + y2) / 2.0
    t1 = math.atan2((y1p - cyp) / ry, (x1p - cxp) / rx)
    t2 = math.atan2((-y1p - cyp) / ry, (-x1p - cxp) / rx)
    dt = t2 - t1
    if sweep and dt < 0:
        dt += 2 * math.pi
    elif not sweep and dt > 0:
        dt -= 2 * math.pi
    n = max(8, int(abs(dt) * max(rx, ry) / 0.5))
    return [(cx + rx * math.cos(t1 + dt * i / n) * cp - ry * math.sin(t1 + dt * i / n) * sp,
             cy + rx * math.cos(t1 + dt * i / n) * sp + ry * math.sin(t1 + dt * i / n) * cp)
            for i in range(n + 1)]


_TOK = re.compile(r"([A-Za-z])|(-?\d*\.?\d+(?:[eE]-?\d+)?)")


def _subpaths(d: str):
    """[(points, closed)] of an absolute path, curves flattened."""
    subs, cur, closed = [], [], False
    cmd, nums, pos, start = None, [], (0.0, 0.0), (0.0, 0.0)
    need = {"M": 2, "L": 2, "Q": 4, "C": 6, "A": 7, "H": 1, "V": 1, "Z": 0}

    def end():
        nonlocal cur, closed
        if len(cur) >= 2:
            subs.append((cur, closed))
        cur, closed = [], False

    def run():
        nonlocal pos, start, cur
        n = need[cmd]
        while n and len(nums) >= n:
            a, nums[:] = nums[:n], nums[n:]
            if cmd == "M":
                end()
                pos = start = (a[0], a[1])
                cur = [pos]
            elif cmd == "L":
                pos = (a[0], a[1])
                cur.append(pos)
            elif cmd == "H":
                pos = (a[0], pos[1])
                cur.append(pos)
            elif cmd == "V":
                pos = (pos[0], a[0])
                cur.append(pos)
            elif cmd == "Q":
                p0, c1, p1 = pos, (a[0], a[1]), (a[2], a[3])
                for i in range(1, 25):
                    t = i / 24.0
                    cur.append(((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * c1[0] + t * t * p1[0],
                                (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * c1[1] + t * t * p1[1]))
                pos = p1
            elif cmd == "C":
                p0, c1, c2, p1 = pos, (a[0], a[1]), (a[2], a[3]), (a[4], a[5])
                for i in range(1, 25):
                    t = i / 24.0
                    u = 1 - t
                    cur.append((u ** 3 * p0[0] + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t ** 3 * p1[0],
                                u ** 3 * p0[1] + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t ** 3 * p1[1]))
                pos = p1
            elif cmd == "A":
                p1 = (a[5], a[6])
                cur.extend(_arc_points(pos, a[0], a[1], a[2], a[3], a[4], p1)[1:])
                pos = p1
    for t in _TOK.finditer(d):
        if t.group(1):
            c = t.group(1)
            assert c.upper() == c, "relative path commands are not used: " + c
            if cmd:
                run()
            cmd, nums = c, []
            if c == "Z":
                closed = True
                pos = start
                end()
                cur = [pos]                # a following drawing command continues from the start
            continue
        nums.append(float(t.group(2)))
        run()
    end()
    return subs


_CSS_RGBA = re.compile(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+)\s*)?\)")
_NAMED = {"red": "#ff0000", "blue": "#0000ff", "white": "#ffffff", "black": "#000000"}


def _paint(v: str | None, default: str):
    """(rgb hex lower case, alpha) of a fill or stroke attribute, whatever notation it uses."""
    if v is None:
        v = default
    v = v.strip().lower()
    if v in ("none", "transparent"):
        return ("none", 1.0)
    m = _CSS_RGBA.match(v)
    if m:
        a = float(m.group(4)) if m.group(4) is not None else 1.0
        return ("#%02x%02x%02x" % tuple(int(m.group(i)) for i in (1, 2, 3)), a)
    if v in _NAMED:
        return (_NAMED[v], 1.0)
    if re.fullmatch(r"#[0-9a-f]{3}", v):
        v = "#" + "".join(c * 2 for c in v[1:])
    if re.fullmatch(r"#[0-9a-f]{8}", v):
        return (v[:7], int(v[7:], 16) / 255.0)
    return (v, 1.0)


class Prim:
    def __init__(self, pts, attrs, tag, gid=None):
        self.pts, self.attrs, self.tag, self.gid = pts, attrs, tag, gid     # gid: the compositing group it is in
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        self.box = (min(xs), min(ys), max(xs), max(ys))

    def label(self):
        return f"{self.tag} box={tuple(round(v, 1) for v in self.box)} {self.attrs}"


def primitives(svg_text: str):
    """Every painted primitive in document order, as sampled outlines with their paint."""
    root = ET.fromstring(svg_text)
    out = []

    groups = [0]

    def walk(el, m, depth, op, gid=None):
        tag = el.tag.replace(NS, "")
        if tag in ("text", "switch", "foreignObject", "defs", "style", "title", "desc"):
            return
        m = _compose(m, _mat(el.get("transform")))
        if tag != "svg" and el.get("opacity"):
            op *= float(el.get("opacity"))
            groups[0] += 1
            gid = groups[0]          # a new layer: its identity, not just its opacity, is compared
        if tag in ("path", "rect", "ellipse", "polygon", "polyline", "line"):
            prim(el, tag, m, depth, op, gid)
        for ch in el:
            walk(ch, m, depth + 1, op, gid)

    def prim(el, tag, m, depth, op, gid):
        fp = _paint(el.get("fill"), "#000000")
        sp = _paint(el.get("stroke"), "none")
        # opacity of an enclosing group stays a separate attribute (a compositing boundary): a layer
        # at 50 % and two paints at 50 % look different where the paints overlap
        fo = float(el.get("fill-opacity", 1)) * fp[1]
        so = float(el.get("stroke-opacity", 1)) * sp[1]
        fill, stroke = fp[0], sp[0]
        if fill == "none" and stroke == "none":
            return                                  # an invisible hit area
        if depth == 1 and tag == "rect" and (el.get("fill") or "").lower() == "#ffffff" and stroke == "none":
            return                                  # our page background
        subs = []
        if tag == "rect":
            x, y = float(el.get("x", 0)), float(el.get("y", 0))
            w, h = float(el.get("width", 0)), float(el.get("height", 0))
            rx = float(el.get("rx", el.get("ry", 0)) or 0)
            ry = float(el.get("ry", el.get("rx", 0)) or 0)
            if rx or ry:
                rx, ry = min(rx, w / 2), min(ry, h / 2)
                d = (f"M{x + rx},{y}L{x + w - rx},{y}A{rx},{ry} 0 0 1 {x + w},{y + ry}L{x + w},{y + h - ry}"
                     f"A{rx},{ry} 0 0 1 {x + w - rx},{y + h}L{x + rx},{y + h}A{rx},{ry} 0 0 1 {x},{y + h - ry}"
                     f"L{x},{y + ry}A{rx},{ry} 0 0 1 {x + rx},{y}Z")
                subs = _subpaths(d)
            else:
                subs = [([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], True)]
        elif tag == "ellipse":
            cx, cy = float(el.get("cx", 0)), float(el.get("cy", 0))
            rx, ry = float(el.get("rx", 0)), float(el.get("ry", 0))
            n = max(32, int(2 * math.pi * max(rx, ry) / STEP))
            subs = [([(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n))
                      for i in range(n)], True)]
        elif tag in ("polygon", "polyline"):
            v = [float(t) for t in re.split(r"[\s,]+", el.get("points", "").strip()) if t]
            subs = [(list(zip(v[0::2], v[1::2])), tag == "polygon")]
        elif tag == "line":
            subs = [([(float(el.get("x1", 0)), float(el.get("y1", 0))),
                      (float(el.get("x2", 0)), float(el.get("y2", 0)))], False)]
        else:
            subs = _subpaths(el.get("d", ""))
        pts = []
        for sub, closed in subs:
            pts.extend(_densify([_apply(m, p) for p in sub], closed))
        if not pts:
            return
        sw = float(el.get("stroke-width", 1)) if stroke != "none" else 0.0
        dash = tuple(round(float(t), 2) for t in re.split(r"[\s,]+", el.get("stroke-dasharray", "").strip()) if t)
        out.append(Prim(pts, {
            "fill": fill, "fo": round(fo, 2) if fill != "none" else 1.0,
            "stroke": stroke, "so": round(so, 2) if stroke != "none" else 1.0,
            "sw": round(sw, 2), "dash": dash if stroke != "none" else (), "grp": round(op, 2),
        }, tag, gid))
    walk(root, [1.0, 0.0, 0.0, 1.0, 0.0, 0.0], 0, 1.0)
    return _join_fill_and_outline(out)


def _join_fill_and_outline(prims):
    """A shape drawn as a fill with no outline followed by the same outline with no fill is one shape
    (draw.io paints some that way, we paint one element): join them."""
    out = []
    for p in prims:
        q = out[-1] if out else None
        if (q is not None and q.attrs["stroke"] == "none" and q.attrs["fill"] != "none"
                and p.attrs["fill"] == "none" and p.attrs["stroke"] != "none"
                and q.gid == p.gid                  # one compositing group, or they are two shapes
                and all(abs(a - b) < 0.01 for a, b in zip(q.box, p.box))
                and _outline_distance(q.pts, p.pts) <= OUTLINE_TOL):
            j = Prim(q.pts, dict(p.attrs, fill=q.attrs["fill"], fo=q.attrs["fo"]), q.tag, q.gid)
            out[-1] = j
        else:
            out.append(p)
    return out


def _anchor(prims, origin=None):
    """Move the drawing so its top left ink corner is the origin: the two exports differ in margin."""
    if not prims:
        return prims, (0.0, 0.0)
    x0 = min(p.box[0] for p in prims) if origin is None else origin[0]
    y0 = min(p.box[1] for p in prims) if origin is None else origin[1]
    return [Prim([(a - x0, b - y0) for a, b in p.pts], p.attrs, p.tag, p.gid) for p in prims], (x0, y0)


def _grid(pts, cell):
    g = {}
    for p in pts:
        g.setdefault((int(p[0] // cell), int(p[1] // cell)), []).append(p)
    return g


def _near(g, p, cell, tol):
    cx, cy = int(p[0] // cell), int(p[1] // cell)
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            for q in g.get((cx + i, cy + j), ()):
                if (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2 <= tol * tol:
                    return True
    return False


def _outline_distance(a, b) -> float:
    """OUTLINE_TOL if every sample of each lies within it of the other, else something larger."""
    ga, gb = _grid(a, 1.0), _grid(b, 1.0)
    for p in a:
        if not _near(gb, p, 1.0, OUTLINE_TOL):
            return OUTLINE_TOL + 1
    for p in b:
        if not _near(ga, p, 1.0, OUTLINE_TOL):
            return OUTLINE_TOL + 1
    return 0.0


def same_primitive(a: Prim, b: Prim) -> bool:
    if a.attrs != b.attrs:
        return False
    if any(abs(p - q) > OUTLINE_TOL + 0.2 for p, q in zip(a.box, b.box)):
        return False
    return _outline_distance(a.pts, b.pts) == 0.0


pairs: list = []        # (index in want, index in got) of the last match()


def groups_agree(want, got, pairs) -> bool:
    """Primitives that share a compositing group in one export share one in the other, and no more."""
    fwd, back = {}, {}
    for i, j in pairs:
        a, b = want[i].gid, got[j].gid
        if (a is None) != (b is None):
            return False
        if a is None:
            continue
        if fwd.setdefault(a, b) != b or back.setdefault(b, a) != a:
            return False
    return True


def match(want, got):
    """(missing, extra, order_ok): the primitives of `want` that have no equal in `got` (each used once),
    the primitives of `got` left over, and whether the matched ones keep their painting order."""
    del pairs[:]
    used, missing, hits = set(), [], []
    for i, w in enumerate(want):
        for j, g in enumerate(got):
            if j not in used and same_primitive(w, g):
                used.add(j)
                hits.append(j)
                pairs.append((i, j))
                break
        else:
            missing.append(i)
    extra = [j for j in range(len(got)) if j not in used]
    return missing, extra, hits == sorted(hits)


# --- text ---------------------------------------------------------------------------------------


def texts(svg_text: str):
    """[(string, x, y, anchor, size, fill, fill-opacity, weight, family, decoration, style, turn)] of
    every <text> element, document order, with the inheritable attributes resolved from ancestors.
    Positions are in page coordinates, ``turn`` is the rotation of the text in degrees."""
    root = ET.fromstring(svg_text)
    out = []
    keys = ("fill", "font-size", "text-anchor", "fill-opacity", "font-weight", "font-family",
            "text-decoration", "font-style")

    def walk(el, m, inh):
        tag = el.tag.replace(NS, "")
        if tag in ("switch", "foreignObject", "defs", "style"):
            return
        m = _compose(m, _mat(el.get("transform")))
        inh = dict(inh)
        for k in keys:
            if el.get(k) is not None:
                inh[k] = el.get(k)
        if tag == "text":
            s = "".join(el.itertext()).strip()
            if s:
                x, y = _apply(m, (float(el.get("x", 0)), float(el.get("y", 0))))
                fill, fa = _paint(inh.get("fill"), "#000000")
                fam = inh.get("font-family", "").split(",")[0].strip("'\" ").lower()
                out.append((s, x, y, inh.get("text-anchor", "start"),
                            float(re.sub(r"[a-z]+$", "", inh.get("font-size", "16"))), fill,
                            round(float(inh.get("fill-opacity", 1)) * fa, 2),
                            "bold" if inh.get("font-weight") in ("bold", "700") else "normal",
                            fam, inh.get("text-decoration", "none"), inh.get("font-style", "normal"),
                            round(math.degrees(math.atan2(m[1], m[0])) % 360, 1)))
            return
        for ch in el:
            walk(ch, m, inh)
    walk(root, [1.0, 0.0, 0.0, 1.0, 0.0, 0.0], {})
    return out


def _clipped_texts(svg_text: str):
    """[(index into texts(), clip rect (x, y, w, h) or None, baseline y)] for the text elements of an
    export, in document order, rect and baseline in the same coordinates; the rect is None for a group
    that is turned."""
    root = ET.fromstring(svg_text)
    rects = {}
    for cp in root.iter(NS + "clipPath"):
        r = cp.find(NS + "rect")
        rects[cp.get("id")] = tuple(float(r.get(k)) for k in ("x", "y", "width", "height"))
    out = []
    n = [0]

    def walk(el, clip, turned):
        tag = el.tag.replace(NS, "")
        if tag in ("switch", "foreignObject", "defs", "style"):
            return
        cp = el.get("clip-path")
        if cp:
            clip = rects.get(re.search(r"#([^)]*)\)", cp).group(1))
        if el.get("transform") and "rotate" in el.get("transform"):
            turned = True
        if tag == "text":
            if "".join(el.itertext()).strip():
                out.append((n[0], None if turned else clip, float(el.get("y", 0))))
                n[0] += 1
            return
        for ch in el:
            walk(ch, clip, turned)
    walk(root, None, False)
    return out


# ---------------------------------------------------------------------------------------------------


def _read(name):
    model = ET.fromstring((REFS / f"{name}.drawio").read_text(encoding="utf-8"))
    ours_svg = drawio_svg.render(model, margin=0).decode("utf-8")
    ref_svg = (REFS / f"{name}.ref.svg").read_text(encoding="utf-8")
    return ours_svg, ref_svg


class TestAgainstDrawIo(unittest.TestCase):
    def check(self, name: str, known_missing=None, known_extra=None, ordered=True, label_boxes=None, mutate=None) -> None:
        """known_missing / known_extra: {index: reason} of primitives we are known to draw differently
        (index into the export's / our list); every other one must match, in painting order.
        label_boxes: {index: ((w, h) of draw.io's, (w, h) of ours)} for the filled box behind a label,
        whose size comes from a browser's text metrics (about 0.8 px higher, a few tenths wider than
        our own measure): each must be the same box, in the same place and paint, with exactly these
        two sizes, and it is then compared like any other primitive."""
        ours_svg, ref_svg = _read(name)
        if mutate is not None:           # lets a test break our output and watch this very pipeline notice
            ours_svg = mutate(ours_svg)
        o = primitives(ours_svg)
        r = primitives(ref_svg)
        o, _ = _anchor(o)
        r, _ = _anchor(r)
        self.assertGreater(len(r), 0)
        for i, (rd, od) in (label_boxes or {}).items():
            def dims(p):
                return (round(p.box[2] - p.box[0], 1), round(p.box[3] - p.box[1], 1))
            self.assertEqual(dims(r[i]), rd, f"{name}: box {i} of draw.io's")
            hits = [j for j, p in enumerate(o) if p.attrs == r[i].attrs and dims(p) == od
                    and abs((p.box[0] + p.box[2]) - (r[i].box[0] + r[i].box[2])) <= 2.0 and abs(p.box[1] - r[i].box[1]) <= 1.5]
            self.assertEqual(len(hits), 1, f"{name}: our box for {i}")
            o[hits[0]] = r[i]
        missing, extra, order_ok = match(r, o)
        km, ke = known_missing or {}, known_extra or {}
        unexpected = [r[i].label() for i in missing if i not in km]
        self.assertEqual(unexpected, [], f"{name}: draw.io draws these, we do not")
        stale = [i for i in km if i not in missing]
        self.assertEqual(stale, [], f"{name}: allowance for primitives that now match")
        unexpected = [o[j].label() for j in extra if j not in ke]
        self.assertEqual(unexpected, [], f"{name}: we draw these, draw.io does not")
        self.assertTrue(groups_agree(r, o, pairs), f"{name}: the compositing groups differ from draw.io's")
        # the order of everything that matched is checked whatever else is allowed
        if ordered:
            self.assertTrue(order_ok, f"{name}: painting order differs from draw.io's")

    def check_text(self, name: str) -> None:
        ours_svg, ref_svg = _read(name)
        o, r = texts(ours_svg), texts(ref_svg)
        # both exports are anchored by the drawing, so compare after moving by the primitives' corner
        po, _ = _anchor(primitives(ours_svg))
        pr, _ = _anchor(primitives(ref_svg))
        ox = min(p.box[0] for p in primitives(ours_svg))
        oy = min(p.box[1] for p in primitives(ours_svg))
        rx = min(p.box[0] for p in primitives(ref_svg))
        ry = min(p.box[1] for p in primitives(ref_svg))
        self.assertGreater(len(r), 0)
        self.assertEqual([t[0] for t in o], [t[0] for t in r], f"{name}: the label strings")
        for a, b in zip(o, r):
            where = f"{name}: {a[0]!r}"
            self.assertLessEqual(abs((a[1] - ox) - (b[1] - rx)), TEXT_TOL, where + " x")
            self.assertLessEqual(abs((a[2] - oy) - (b[2] - ry)), TEXT_TOL, where + " y")
            self.assertEqual(a[3], b[3], where + " anchor")
            self.assertAlmostEqual(a[4], b[4], delta=0.6, msg=where + " size")
            self.assertEqual(a[5], b[5], where + " colour")
            self.assertAlmostEqual(a[6], b[6], places=2, msg=where + " alpha")
            self.assertEqual(a[7], b[7], where + " weight")
            self.assertEqual(a[8], b[8], where + " family")
            self.assertEqual(a[9], b[9], where + " decoration")
            self.assertEqual(a[10], b[10], where + " style")
            self.assertAlmostEqual(a[11], b[11], delta=0.2, msg=where + " turn")

    def test_the_comparator_sees_compositing_group_boundaries(self) -> None:
        rects = '<rect x="0" y="0" width="20" height="20" fill="#f00"/><rect x="10" y="10" width="20" height="20" fill="#00f"/>'
        one = f'<svg xmlns="http://www.w3.org/2000/svg"><g opacity="0.5">{rects}</g></svg>'
        two = ('<svg xmlns="http://www.w3.org/2000/svg"><g opacity="0.5"><rect x="0" y="0" width="20" height="20" fill="#f00"/></g>'
               '<g opacity="0.5"><rect x="10" y="10" width="20" height="20" fill="#00f"/></g></svg>')
        a, b = primitives(one), primitives(two)
        self.assertEqual(match(a, b)[:2], ([], []))          # same primitives, same opacity values
        self.assertFalse(groups_agree(a, b, list(pairs)))     # not the same layers
        match(a, primitives(one))
        self.assertTrue(groups_agree(a, primitives(one), list(pairs)))

    def test_group_identity_survives_the_whole_reference_pipeline(self) -> None:
        # splitting every multi-child opacity group into one group per child leaves every primitive
        # and every opacity value as they were; only the compositing differs
        def split(svg: str) -> str:
            root = ET.fromstring(svg)
            n = 0
            for parent in list(root.iter()):
                for k, g in reversed(list(enumerate(list(parent)))):
                    if g.tag == NS + "g" and g.get("opacity") and len(g) > 1:
                        parent.remove(g)
                        for j, child in enumerate(list(g)):
                            twin = ET.Element(g.tag, dict(g.attrib))
                            twin.append(child)
                            parent.insert(k + j, twin)
                            n += 1
            self.assertGreater(n, 1, "the mutation found no opacity group to split")
            return ET.tostring(root, encoding="unicode")
        self.check("opacity-group")
        with self.assertRaises(AssertionError) as caught:
            self.check("opacity-group", mutate=split)
        # either the shape's fill and outline no longer join (they are no longer one layer) or the
        # groups themselves are seen to differ: the identities reach the comparison
        self.assertRegex(str(caught.exception), r"compositing groups|draw\.io draws these")

    def test_the_label_box_allowance_is_constrained(self) -> None:
        bad = {51: ((28.0, 14.0), (27.7, 13.2))}
        with self.assertRaises(AssertionError):
            self.check("edge-labels", label_boxes={1: ((63.0, 14.0), (10.0, 13.2))})
        del bad

    def test_every_reference_is_covered(self) -> None:
        names = {p.name[:-len(".ref.svg")] for p in REFS.glob("*.ref.svg")}
        self.assertGreaterEqual(len(names), 16)
        self.assertEqual(names, {p.stem for p in REFS.glob("*.drawio")})

    def test_the_comparator_tells_a_triangle_from_a_rectangle(self) -> None:
        tri = '<svg xmlns="http://www.w3.org/2000/svg"><path d="M 0 0 L 80 30 L 0 60 Z" fill="#fff" stroke="#000"/></svg>'
        rect = '<svg xmlns="http://www.w3.org/2000/svg"><rect x="0" y="0" width="80" height="60" fill="#fff" stroke="#000"/></svg>'
        poly = '<svg xmlns="http://www.w3.org/2000/svg"><polygon points="0,0 80,30 0,60" fill="#fff" stroke="#000"/></svg>'
        a, b, c = primitives(tri), primitives(rect), primitives(poly)
        self.assertFalse(same_primitive(a[0], b[0]))
        self.assertTrue(same_primitive(a[0], c[0]))
        rounded = ('<svg xmlns="http://www.w3.org/2000/svg"><rect x="0" y="0" width="80" height="60" rx="10" '
                   'fill="#fff" stroke="#000"/></svg>')
        self.assertFalse(same_primitive(b[0], primitives(rounded)[0]))

    def test_triangles_in_every_direction_and_flip(self) -> None:
        self.check("triangles")

    def test_swimlanes_in_every_direction_and_flip(self) -> None:
        self.check("swimlanes")

    def test_rounded_swimlanes(self) -> None:
        self.check("rounded-swimlane")

    def test_basic_shapes(self) -> None:
        self.check("basic-shapes")

    def test_colour_notations_and_opacities(self) -> None:
        self.check("colours")

    def test_archimate(self) -> None:
        self.check("archimate")

    def test_archimate_icon_widths(self) -> None:
        self.check("archimate-widths")

    def test_archimate_standalone_symbols(self) -> None:
        self.check("archimate-standalone")

    def test_archimate_ink_colour(self) -> None:
        self.check("archimate-ink")

    def test_self_loops_on_every_terminal_shape(self) -> None:
        self.check("loops")

    def test_rounded_rhombus(self) -> None:
        self.check("rhombus-rounded")

    def test_edge_labels_on_bends_and_with_offsets(self) -> None:
        # the white box behind each label is a browser's measure (14 x 14), ours is 14.2 x 13.2
        self.check("edge-label-bends", label_boxes={i: ((14.0, 14.0), (14.2, 13.2)) for i in range(2, 19, 2)})
        self.check_text("edge-label-bends")

    def test_edge_labels_with_non_relative_geometry(self) -> None:
        self.check("edge-label-nonrelative", label_boxes={i: ((16.0, 14.0), (16.1, 13.2)) for i in (2, 4, 6)})
        self.check_text("edge-label-nonrelative")

    def test_hidden_terminals_clear_edges_that_have_points_too(self) -> None:
        self.check("hidden-with-points", label_boxes={4: ((23.0, 14.0), (22.8, 13.2))})

    def test_native_cylinder_label_margins(self) -> None:
        self.check("cylinder-label")
        self.check_text("cylinder-label")

    def test_native_cylinder_size(self) -> None:
        self.check("cylinder-size")

    def test_swimlane_line(self) -> None:
        self.check("swimlane-line")

    def test_native_cylinder(self) -> None:
        self.check("cylinder-native")

    def test_edge_label_wrapping_width(self) -> None:
        """draw.io lays a wrapped edge label out in a box of labelWidth (else the geometry's width, else
        nothing) plus 2 px: the export's flex container carries that width. The breaks themselves are a
        browser's, so what is compared is the width we wrap at."""
        ours_svg, ref_svg = _read("edge-label-wrap")
        want = [float(w) for w in re.findall(
            r"justify-content: unsafe center; width: ([\d.]+)px; height: 1px", ref_svg)]
        model = ET.fromstring((REFS / "edge-label-wrap.drawio").read_text(encoding="utf-8"))
        page = drawio_svg._Page(drawio_svg._model_of(model), margin=0, background=None, label_at=None)
        page.render()
        got = [page._edge_label_width(page.cells[f"ew{k}"]) for k in range(len(want))]
        self.assertEqual(len(want), 6)
        self.assertEqual(got, want)
        # and the picture breaks where that width says: the whole label on one line in a 122 px box,
        # one word per line in the two 2 px ones
        strings = [t[0] for t in texts(ours_svg)]
        self.assertEqual(strings[0], "Sends data to service")
        self.assertGreaterEqual(strings.count("service"), 2)

    def test_bpmn_events(self) -> None:
        self.check("bpmn-events")

    def test_bpmn_tasks_and_gateways(self) -> None:
        self.check("bpmn-tasks")

    def test_bpmn_pool(self) -> None:
        self.check("bpmn-pool")

    def test_c4(self) -> None:
        self.check("c4")

    def test_c4_paints(self) -> None:
        self.check("c4-paints")

    def test_connector_routers(self) -> None:
        self.check("routers")

    def test_perimeters(self) -> None:
        self.check("perimeters")

    def test_line_hops(self) -> None:
        self.check("hops")

    def test_rotated_and_flipped_terminals(self) -> None:
        self.check("rotated-terminals")

    def test_ports_turn_with_their_parent(self) -> None:
        self.check("ports")

    def test_port_terminals(self) -> None:
        self.check("port-terminals")

    def test_collapsed_container_ends(self) -> None:
        self.check("collapsed")

    def test_hidden_terminals(self) -> None:
        self.check("hidden")

    def test_every_registered_marker(self) -> None:
        self.check("markers")

    def test_marker_fill_and_stroke_opacity(self) -> None:
        self.check("marker-opacity")

    def test_text_and_swimlane_alpha(self) -> None:
        self.check("alpha-text")
        self.check_text("alpha-text")

    def test_rounded_triangles_and_swimlane_arcs(self) -> None:
        self.check("rounded-polygons")

    # The box behind a label is sized from a browser's text metrics: a little higher (14 against 13.2)
    # and a few tenths wider or narrower than our own measure. Same place, same paint, these sizes.
    LABEL_BOXES = {
        "labels": {51: ((28.0, 14.0), (27.7, 13.2))},
        "named-styles": {2: ((53.0, 15.0), (52.7, 14.4))},
        "edge-labels": {i: ((63.0, 14.0), (63.2, 13.2)) for i in (1, 3, 5, 7, 9, 11, 13, 15, 17, 19)}
        | {21: ((91.0, 18.0), (91.5, 16.8)), 23: ((68.0, 14.0), (69.3, 13.2)),
           25: ((69.0, 14.0), (69.3, 13.2)), 27: ((88.0, 14.0), (69.3, 13.2)), 29: ((69.0, 14.0), (69.3, 13.2))},
    }

    def test_labels(self) -> None:
        self.check("labels", label_boxes=self.LABEL_BOXES["labels"])
        self.check_text("labels")

    def test_edge_label_alignment_and_spacing(self) -> None:
        # box 27 is Courier New, which has the width of a monospace font in a browser (88 px against the
        # 69.3 px we measure with Helvetica's widths): the same box about its centre, in the same paint
        self.check("edge-labels", label_boxes=self.LABEL_BOXES["edge-labels"])
        self.check_text("edge-labels")

    def test_overflow_hidden_clips_where_draw_io_clips(self) -> None:
        """draw.io clips the label with a clipPath; Word cannot be trusted with one, so we leave out
        every line that is not wholly inside the clip rectangle draw.io uses and shorten the ones that
        are too wide. What we do draw is where draw.io draws it; what we leave out is not wholly inside."""
        self.check("overflow")
        ours_svg, ref_svg = _read("overflow")
        o, r = texts(ours_svg), texts(ref_svg)
        clips = _clipped_texts(ref_svg)                     # [(text index, clip rect)]
        self.assertGreater(len(clips), 5)
        ox = min(p.box[0] for p in primitives(ours_svg))
        oy = min(p.box[1] for p in primitives(ours_svg))
        rx = min(p.box[0] for p in primitives(ref_svg))
        ry = min(p.box[1] for p in primitives(ref_svg))
        j = 0
        for i, (_, rect, base_y) in enumerate(clips):
            t = r[i]
            fits = rect is not None and (base_y - _BASE * t[4] >= rect[1] - 0.6
                                         and base_y - _BASE * t[4] + round(_LINE * t[4]) <= rect[1] + rect[3] + 0.6)
            kept = j < len(o) and o[j][0] == t[0] and abs((o[j][2] - oy) - (t[2] - ry)) <= TEXT_TOL
            if kept:
                self.assertLessEqual(abs((o[j][1] - ox) - (t[1] - rx)) if o[j][3] == t[3] else 0, TEXT_TOL + 6)
                j += 1
            elif rect is not None:
                self.assertFalse(fits, f"overflow: {t[0]!r} lies inside draw.io's clip and we left it out")
        self.assertEqual(j, len(o), "overflow: lines we draw that draw.io does not")

    def test_overall_opacity_is_per_paint_unless_opacity_group(self) -> None:
        self.check("opacity")

    def test_captions_outside_a_shape_ignore_its_own_label_bounds(self) -> None:
        self.check("captions")
        self.check_text("captions")

    def test_plain_text_label_wraps_as_draw_io_wraps_it(self) -> None:
        """draw.io's Graph treats whiteSpace=wrap as html for layout: the export keeps the label in a
        foreignObject whose bitmap fallback is two lines high, and no <text> at all."""
        ours_svg, ref_svg = _read("wrap-plain")
        self.assertIn("<foreignObject", ref_svg)
        self.assertNotIn("<text", ref_svg.split("<switch>")[1].split("</foreignObject>")[0])
        self.assertIn("Alpha Bravo Charlie", ref_svg)
        self.assertEqual(len(re.findall(r"<text", ours_svg)), 2)
        self.assertEqual([t[0] for t in texts(ours_svg)], ["Alpha Bravo", "Charlie"])

    def test_legacy_bpmn_shape_backgrounds_outlines_and_symbols(self) -> None:
        self.check("bpmn-shape")

    def test_opacity_group_on_template_shapes_and_connectors(self) -> None:
        self.check("opacity-group")

    def test_named_styles(self) -> None:
        self.check("named-styles", label_boxes=self.LABEL_BOXES["named-styles"])
        self.check_text("named-styles")

    def test_hexagon_sizes_and_perimeters(self) -> None:
        self.check("hexagons")


if __name__ == "__main__":
    unittest.main()
