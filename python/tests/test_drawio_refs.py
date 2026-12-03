"""The renderer against draw.io's own export.

``corpus/drawio/refs/<name>.drawio`` is a model; ``<name>.ref.svg`` is what the draw.io desktop app
exported for it (``tools/gen_corpus_drawio_refs.py``). Neither was written by ``drawio_svg``. Each
case renders the model here and compares the two as geometry: every painted primitive of the export
(path, rect, ellipse, polygon; text left out) must have a primitive of ours with the same outline
box, fill, stroke, stroke width, dash and opacities, and the other way round.
"""

from __future__ import annotations

import math
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from excalicore import drawio_svg

REFS = Path(__file__).resolve().parents[2] / "corpus" / "drawio" / "refs"
NS = "{http://www.w3.org/2000/svg}"
TOL = 0.06          # px: draw.io rounds to 2 decimals, we to 2


# --- reading an SVG as a list of painted primitives -------------------------------------------


def _mat(tf: str | None):
    m = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]          # a b c d e f

    def mul(a, b):
        return [a[0] * b[0] + a[2] * b[1], a[1] * b[0] + a[3] * b[1],
                a[0] * b[2] + a[2] * b[3], a[1] * b[2] + a[3] * b[3],
                a[0] * b[4] + a[2] * b[5] + a[4], a[1] * b[4] + a[3] * b[5] + a[5]]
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
        m = mul(m, t)
    return m


def _compose(a, b):
    return [a[0] * b[0] + a[2] * b[1], a[1] * b[0] + a[3] * b[1],
            a[0] * b[2] + a[2] * b[3], a[1] * b[2] + a[3] * b[3],
            a[0] * b[4] + a[2] * b[5] + a[4], a[1] * b[4] + a[3] * b[5] + a[5]]


def _apply(m, x, y):
    return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])


def _path_points(d: str):
    """Every coordinate pair of an absolute path (control points too), arcs by their ends."""
    pts, cmd, nums = [], None, []
    need = {"M": 2, "L": 2, "Q": 4, "C": 6, "A": 7, "H": 1, "V": 1, "Z": 0}
    cx = cy = 0.0
    for tok in re.finditer(r"([A-Za-z])|(-?\d*\.?\d+(?:e-?\d+)?)", d):
        if tok.group(1):
            cmd, nums = tok.group(1), []
            continue
        nums.append(float(tok.group(2)))
        n = need.get(cmd.upper(), 0)
        while n and len(nums) >= n:
            a, nums = nums[:n], nums[n:]
            if cmd == "H":
                cx = a[0]
            elif cmd == "V":
                cy = a[0]
            elif cmd == "A":
                cx, cy = a[5], a[6]
                pts.append((cx, cy))
            else:
                for i in range(0, n - 1, 2):
                    pts.append((a[i], a[i + 1]))
                cx, cy = a[-2], a[-1]
    return pts


_CSS_RGBA = re.compile(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+)\s*)?\)")
_NAMED = {"red": "#ff0000", "blue": "#0000ff", "white": "#ffffff", "black": "#000000"}


def _paint(v: str | None):
    """(rgb hex, alpha) of a fill or stroke attribute, whatever notation it uses."""
    if v is None:
        return ("#000000", 1.0)         # SVG's default fill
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


def primitives(svg_text: str):
    """[(kind, (x0, y0, x1, y1), attrs)] for every painted primitive, in document order."""
    root = ET.fromstring(svg_text)
    out = []

    def walk(el, m, depth, op=1.0):
        tag = el.tag.replace(NS, "")
        if tag in ("text", "switch", "foreignObject", "defs", "style", "title", "desc"):
            return
        m = _compose(m, _mat(el.get("transform")))
        if tag != "svg" and el.get("opacity"):
            op *= float(el.get("opacity"))
        if tag in ("path", "rect", "ellipse", "polygon", "polyline", "line"):
            prim(el, tag, m, depth, op)
        for ch in el:
            walk(ch, m, depth + 1, op)

    def prim(el, tag, m, depth, op=1.0):
        fp = _paint(el.get("fill"))
        sp = _paint(el.get("stroke", "none"))
        own = float(el.get("opacity", 1)) if False else 1.0
        fo = float(el.get("fill-opacity", 1)) * fp[1] * op
        so = float(el.get("stroke-opacity", 1)) * sp[1] * op
        fill = fp[0]
        stroke = sp[0]
        if fill == "none" and stroke == "none":
            return                                  # an invisible hit area
        if depth == 1 and tag == "rect" and el.get("fill", "").lower() == "#ffffff" and stroke == "none":
            return                                  # our page background
        if tag == "rect":
            x, y = float(el.get("x", 0)), float(el.get("y", 0))
            w, h = float(el.get("width", 0)), float(el.get("height", 0))
            pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        elif tag == "ellipse":
            cx, cy = float(el.get("cx", 0)), float(el.get("cy", 0))
            rx, ry = float(el.get("rx", 0)), float(el.get("ry", 0))
            pts = [(cx - rx, cy - ry), (cx + rx, cy + ry)]
        elif tag in ("polygon", "polyline"):
            v = [float(t) for t in re.split(r"[\s,]+", el.get("points", "").strip()) if t]
            pts = list(zip(v[0::2], v[1::2]))
        elif tag == "line":
            pts = [(float(el.get(k, 0)), float(el.get(j, 0))) for k, j in (("x1", "y1"), ("x2", "y2"))]
        else:
            pts = _path_points(el.get("d", ""))
        if not pts:
            return
        if tag == "ellipse" and abs(m[1]) < 1e-9 and abs(m[2]) < 1e-9:
            pts = [_apply(m, *p) for p in pts]
        else:
            pts = [_apply(m, *p) for p in pts]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        sw = float(el.get("stroke-width", 1)) if stroke != "none" else 0.0
        dash = tuple(round(float(t), 2) for t in re.split(r"[\s,]+", el.get("stroke-dasharray", "").strip()) if t)
        out.append(("shape", (min(xs), min(ys), max(xs), max(ys)), {
            "fill": fill, "fo": round(fo, 2) if fill != "none" else 1.0,
            "stroke": stroke, "so": round(so, 2) if stroke != "none" else 1.0,
            "sw": round(sw, 2), "dash": dash if stroke != "none" else (),
        }))
    walk(root, [1.0, 0.0, 0.0, 1.0, 0.0, 0.0], 0)
    return _join_fill_and_outline(out)


def _join_fill_and_outline(prims):
    """A shape drawn as a fill with no outline followed by the same outline with no fill is one shape
    (draw.io paints some that way, we paint one element): join them."""
    out = []
    for p in prims:
        q = out[-1] if out else None
        if (q is not None and q[1] == p[1] and q[2]["stroke"] == "none" and q[2]["fill"] != "none"
                and p[2]["fill"] == "none" and p[2]["stroke"] != "none"):
            out[-1] = (q[0], q[1], dict(p[2], fill=q[2]["fill"], fo=q[2]["fo"]))
        else:
            out.append(p)
    return out


def _same(a, b) -> bool:
    if a[2] != b[2]:
        return False
    return all(abs(p - q) <= TOL for p, q in zip(a[1], b[1]))


def _anchor(prims):
    """Move the drawing so its top left ink corner is the origin: the two exports differ in margin."""
    if not prims:
        return prims
    x0 = min(p[1][0] for p in prims)
    y0 = min(p[1][1] for p in prims)
    return [(k, (b[0] - x0, b[1] - y0, b[2] - x0, b[3] - y0), a) for k, b, a in prims]


def unmatched(want, got):
    """Primitives of `want` with no equal one in `got` (each used once)."""
    pool = list(got)
    missing = []
    for w in want:
        for i, g in enumerate(pool):
            if _same(w, g):
                del pool[i]
                break
        else:
            missing.append(w)
    return missing


# ---------------------------------------------------------------------------------------------------


class TestAgainstDrawIo(unittest.TestCase):
    def check(self, name: str, allow_missing: int = 0, allow_extra: int = 0) -> None:
        model = ET.fromstring((REFS / f"{name}.drawio").read_text(encoding="utf-8"))
        ours = _anchor(primitives(drawio_svg.render(model, margin=0).decode("utf-8")))
        ref = _anchor(primitives((REFS / f"{name}.ref.svg").read_text(encoding="utf-8")))
        self.assertGreater(len(ref), 0)
        missing = unmatched(ref, ours)       # draw.io draws it, we do not (or elsewhere)
        extra = unmatched(ours, ref)         # we draw it, draw.io does not
        self.assertLessEqual(len(missing), allow_missing, f"{name}: draw.io draws, we do not: {missing[:4]}")
        self.assertLessEqual(len(extra), allow_extra, f"{name}: we draw, draw.io does not: {extra[:4]}")

    def test_every_reference_is_covered(self) -> None:
        names = {p.name[:-len(".ref.svg")] for p in REFS.glob("*.ref.svg")}
        self.assertGreaterEqual(len(names), 16)
        self.assertEqual(names, {p.stem for p in REFS.glob("*.drawio")})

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

    def test_bpmn_events(self) -> None:
        self.check("bpmn-events")

    def test_bpmn_tasks_and_gateways(self) -> None:
        self.check("bpmn-tasks")

    def test_bpmn_pool(self) -> None:
        self.check("bpmn-pool")

    def test_c4(self) -> None:
        # draw.io fills the browser and device frames as one piece and we paint them in strips
        # (header, body, bezel), so these pieces are compared by count, not one to one
        self.check("c4", allow_missing=3, allow_extra=24)

    def test_connector_routers(self) -> None:
        self.check("routers")

    def test_line_hops(self) -> None:
        self.check("hops")

    def test_rotated_and_flipped_terminals(self) -> None:
        self.check("rotated-terminals")

    def test_ports_turn_with_their_parent(self) -> None:
        self.check("ports")

    def test_collapsed_container_ends(self) -> None:
        self.check("collapsed")

    def test_every_registered_marker(self) -> None:
        # draw.io draws the half circle of two markers with a curve, we with an arc: same ink,
        # different outline box for a path reader that takes arcs by their ends
        self.check("markers", allow_missing=4, allow_extra=4)


if __name__ == "__main__":
    unittest.main()
