"""The draw.io builder: containment, attachment, and the two files.

Structural checks only; whether draw.io itself accepts the output was checked
by exporting through the draw.io desktop CLI (``drawio -x -f png``), which
renders the ``.drawio`` and the ``.drawio.svg`` identically.
"""

from __future__ import annotations

import json
import re
import unittest
import xml.etree.ElementTree as ET

from pathlib import Path

from excalicore import drawio

SVG = "{http://www.w3.org/2000/svg}"


def board() -> drawio.Diagram:
    """An outer region holding an inner one; a box in each; one arrow with a
    bend and one straight."""
    d = drawio.Diagram("Board & <co>")
    d.container("inner", "Inner", (120, 140, 400, 200), parent="outer",
                style={"rounded": "1", "fillColor": "#eeeeee"})
    d.container("outer", "Outer", (100, 100, 700, 400))
    d.vertex("a", ["A box", "its tech"], (150, 200, 120, 60), parent="inner")
    d.vertex("db", ["Store"], (600, 200, 120, 60), shape="cylinder", parent="outer")
    d.vertex("who", ["Someone"], (0, 0, 60, 60), shape="actor")
    d.edge("ab", "a", "db", [(270, 230), (400, 230), (400, 220), (600, 220)],
           ["reads"], style={"strokeColor": "#123456"})
    d.edge("wa", "who", "a", [(30, 60), (180, 200)])
    return d


def cells(tree: ET.Element) -> dict[str, ET.Element]:
    return {c.get("id"): c for c in tree.iter("mxCell")}


def style(cell: ET.Element) -> dict[str, str]:
    parts = [p for p in cell.get("style", "").strip(";").split(";") if p]
    return dict(p.split("=", 1) for p in parts)


def geo(cell: ET.Element) -> tuple[float, ...]:
    g = cell.find("mxGeometry")
    return tuple(float(g.get(k)) for k in ("x", "y", "width", "height"))


class TestTheFile(unittest.TestCase):
    def test_an_uncompressed_mxfile_with_the_two_root_cells(self) -> None:
        tree = ET.fromstring(board().to_drawio())
        self.assertEqual(tree.tag, "mxfile")
        self.assertEqual(tree.find("diagram").get("name"), "Board & <co>")
        ids = [c.get("id") for c in tree.iter("mxCell")]
        self.assertEqual(ids[:2], ["0", "1"])
        self.assertEqual(len(ids), len(set(ids)))

    def test_a_parent_is_written_before_anything_inside_it(self) -> None:
        order = [c.get("id") for c in board().to_mxfile().iter("mxCell")]
        for cell in board().to_mxfile().iter("mxCell"):
            parent = cell.get("parent")
            if parent:
                self.assertLess(order.index(parent), order.index(cell.get("id")))
        self.assertEqual(order[-2:], ["ab", "wa"])

    def test_a_duplicate_id_is_refused(self) -> None:
        d = drawio.Diagram("x")
        d.vertex("a", [], (0, 0, 1, 1))
        with self.assertRaises(ValueError):
            d.vertex("a", [], (0, 0, 1, 1))

    def test_a_parent_that_is_not_a_container_is_refused(self) -> None:
        d = drawio.Diagram("x")
        d.vertex("a", [], (0, 0, 1, 1))
        d.vertex("b", [], (0, 0, 1, 1), parent="a")
        with self.assertRaises(ValueError):
            d.to_mxfile()

    def test_a_containment_cycle_is_refused(self) -> None:
        d = drawio.Diagram("x")
        d.container("p", "", (0, 0, 1, 1), parent="q")
        d.container("q", "", (0, 0, 1, 1), parent="p")
        with self.assertRaises(ValueError):
            d.to_mxfile()

    def test_an_edge_to_nothing_is_refused(self) -> None:
        d = drawio.Diagram("x")
        d.vertex("a", [], (0, 0, 1, 1))
        d.edge("e", "a", "ghost", [(0, 0), (1, 1)])
        with self.assertRaises(ValueError):
            d.to_mxfile()

    def test_an_edge_needs_two_points(self) -> None:
        with self.assertRaises(ValueError):
            drawio.Diagram("x").edge("e", "a", "b", [(0, 0)])

    def test_an_unknown_shape_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            drawio.Diagram("x").vertex("a", [], (0, 0, 1, 1), shape="hexagon")


class TestContainment(unittest.TestCase):
    def test_a_child_is_stored_relative_to_its_parent(self) -> None:
        found = cells(board().to_mxfile())
        self.assertEqual(found["inner"].get("parent"), "outer")
        self.assertEqual(geo(found["inner"]), (20.0, 40.0, 400.0, 200.0))
        self.assertEqual(found["a"].get("parent"), "inner")
        self.assertEqual(geo(found["a"]), (30.0, 60.0, 120.0, 60.0))

    def test_a_cell_without_a_parent_sits_on_the_root_layer(self) -> None:
        found = cells(board().to_mxfile())
        self.assertEqual(found["outer"].get("parent"), "1")
        self.assertEqual(geo(found["who"]), (0.0, 0.0, 60.0, 60.0))

    def test_a_container_is_a_container(self) -> None:
        s = style(cells(board().to_mxfile())["inner"])
        self.assertEqual(s["container"], "1")
        self.assertEqual(s["collapsible"], "0")
        self.assertEqual(s["fillColor"], "#eeeeee")


class TestShapes(unittest.TestCase):
    def test_the_shape_is_the_leading_token(self) -> None:
        found = cells(board().to_mxfile())
        self.assertTrue(found["db"].get("style").startswith("shape=cylinder3;"))
        self.assertTrue(found["who"].get("style").startswith("shape=umlActor;"))
        self.assertFalse(found["a"].get("style").startswith("shape="))

    def test_the_callers_style_wins_over_the_structural_default(self) -> None:
        d = drawio.Diagram("x")
        d.vertex("a", [], (0, 0, 1, 1), shape="actor",
                 style={"verticalLabelPosition": "top"})
        s = style(cells(d.to_mxfile())["a"])
        self.assertEqual(s["verticalLabelPosition"], "top")

    def test_the_font_family_is_the_diagrams_unless_a_cell_says_otherwise(self) -> None:
        d = drawio.Diagram("x", font_family="Inter")
        d.vertex("a", [], (0, 0, 1, 1))
        d.vertex("b", [], (0, 0, 1, 1), style={"fontFamily": "Mono"})
        found = cells(d.to_mxfile())
        self.assertEqual(style(found["a"])["fontFamily"], "Inter")
        self.assertEqual(style(found["b"])["fontFamily"], "Mono")

    def test_lines_are_escaped_html_joined_with_br(self) -> None:
        d = drawio.Diagram("x")
        d.vertex("a", ["A <b> & co", "tech"], (0, 0, 1, 1))
        self.assertEqual(
            cells(d.to_mxfile())["a"].get("value"), "A &lt;b&gt; &amp; co<br>tech"
        )


class TestEdges(unittest.TestCase):
    def test_an_edge_is_attached_at_both_ends(self) -> None:
        e = cells(board().to_mxfile())["ab"]
        self.assertEqual((e.get("source"), e.get("target")), ("a", "db"))
        self.assertEqual(e.get("parent"), "1")
        self.assertEqual(e.get("edge"), "1")

    def test_the_ends_are_pinned_where_they_meet_the_boxes(self) -> None:
        s = style(cells(board().to_mxfile())["ab"])
        # (270, 230) on a (150, 200, 120, 60) box: the right face, halfway down.
        self.assertEqual((s["exitX"], s["exitY"]), ("1.0", "0.5"))
        # (600, 220) on a (600, 200, 120, 60) box: the left face, a third down.
        self.assertEqual((s["entryX"], s["entryY"]), ("0.0", "0.3333"))
        self.assertEqual((s["exitPerimeter"], s["entryPerimeter"]), ("0", "0"))

    def test_the_points_between_the_ends_become_waypoints(self) -> None:
        g = cells(board().to_mxfile())["ab"].find("mxGeometry")
        self.assertEqual(
            [(p.get("x"), p.get("y")) for p in g.find("Array")],
            [("400", "230"), ("400", "220")],
        )
        self.assertEqual(g.find("mxPoint[@as='sourcePoint']").get("x"), "270")

    def test_a_straight_edge_has_no_waypoints(self) -> None:
        self.assertIsNone(cells(board().to_mxfile())["wa"].find("mxGeometry/Array"))


class TestTheSvg(unittest.TestCase):
    def test_the_svg_carries_the_same_mxfile_in_content(self) -> None:
        d = board()
        svg = ET.fromstring(d.to_svg())
        self.assertEqual(svg.tag, f"{SVG}svg")
        self.assertEqual(
            ET.tostring(ET.fromstring(svg.get("content"))), ET.tostring(d.to_mxfile())
        )

    def test_every_edge_is_a_path_with_an_arrowhead_path_in_its_colour(self) -> None:
        svg = ET.fromstring(board().to_svg())
        self.assertEqual(svg.findall(f".//{SVG}polyline"), [])
        self.assertEqual(list(svg.iter(f"{SVG}marker")), [])
        heads = [p for p in svg.iter(f"{SVG}path")
                 if p.get("fill") == "#123456" and p.get("d", "").endswith("Z")]
        self.assertEqual(len(heads), 1)
        self.assertTrue(any(p.get("stroke") == "#123456" and p.get("fill") == "none"
                            for p in svg.iter(f"{SVG}path")))

    def test_the_text_is_drawn(self) -> None:
        texts = ["".join(t.itertext()) for t in ET.fromstring(board().to_svg()).iter(f"{SVG}text")]
        for text in ("Outer", "Inner", "A box", "its tech", "Store", "Someone", "reads"):
            self.assertIn(text, texts)

    def test_a_long_line_is_wrapped_to_its_box(self) -> None:
        d = drawio.Diagram("x")
        d.vertex("a", ["one two three four five six seven eight nine ten"],
                 (0, 0, 100, 80), style={"fontSize": "14"})
        lines = ["".join(t.itertext()) for t in ET.fromstring(d.to_svg()).iter(f"{SVG}text")]
        self.assertGreater(len(lines), 1)
        self.assertTrue(all(len(s) <= 14 for s in lines), lines)

    def test_a_rectangle_is_drawn_on_the_half_pixel_like_draw_io(self) -> None:
        d = drawio.Diagram("x")
        d.vertex("a", ["A"], (10, 20, 100, 40))
        svg = d.to_svg().decode()
        self.assertIn('transform="translate(0.5 0.5)"', svg)
        self.assertIn('<rect x="10" y="20" width="100" height="40"', svg)

    def test_shadow_is_an_offset_copy_underneath_without_a_filter(self) -> None:
        d = drawio.Diagram("x")
        d.vertex("a", ["A"], (10, 20, 100, 40), style={"shadow": "1"})
        svg = d.to_svg().decode()
        self.assertNotIn("filter", svg)
        root = ET.fromstring(svg)
        rects = [r for r in root.iter(f"{SVG}rect") if r.get("width") == "100"]
        self.assertEqual(len(rects), 2)
        shadow, shape = rects  # the shadow is painted first
        self.assertEqual((shadow.get("fill"), shadow.get("fill-opacity")), ("#000000", "0.25"))
        self.assertEqual(shape.get("fill"), "#ffffff")
        self.assertIn('translate(2,3)', svg)
        # the page grows to hold it: 10+100+2 right edge, 20+40+3 bottom edge, plus the 20 margin
        x, y, w, h = map(float, root.get("viewBox").split())
        self.assertGreaterEqual(x + w, 10 + 100 + 2 + 20)
        self.assertGreaterEqual(y + h, 20 + 40 + 3 + 20)

    def test_shadow_takes_draw_io_style_keys(self) -> None:
        d = drawio.Diagram("x")
        d.vertex("a", ["A"], (10, 20, 100, 40), style={
            "shadow": "1", "shadowColor": "#336699", "shadowOpacity": "50",
            "shadowOffsetX": "4", "shadowOffsetY": "6"})
        svg = d.to_svg().decode()
        self.assertIn('translate(4,6)', svg)
        self.assertIn('fill="#336699" stroke="#336699" fill-opacity="0.5"', svg)

    def test_to_svg_accepts_an_enriched_mxfile(self) -> None:
        d = board()
        tree = d.to_mxfile()
        tree.find(".//mxCell[@id='a']").set("value", "Replaced")
        svg = d.to_svg(mxfile=tree).decode()
        self.assertIn("Replaced", svg)
        self.assertIn("Replaced", ET.fromstring(svg).get("content"))

    def test_the_viewbox_encloses_every_cell(self) -> None:
        d = board()
        x, y, w, h = map(float, ET.fromstring(d.to_svg()).get("viewBox").split())
        bx, by, bw, bh = d.bounds()
        self.assertLessEqual((x, y), (bx, by))
        self.assertGreaterEqual(x + w, bx + bw)
        self.assertGreaterEqual(y + h, by + bh)


WORD_UNSAFE = ("<style", "foreignObject", "<marker", "filter", "<use", "<image", "<switch")


class TestWordSafety(unittest.TestCase):
    """Word's SVG renderer draws presentation attributes only."""

    def check(self, svg: bytes) -> None:
        root = ET.fromstring(svg.decode())
        # the embedded model (the ``content`` attribute) is data, not drawing: look at the drawing only
        for el in root.iter():
            tag = el.tag.split("}")[-1]
            self.assertNotIn(tag, ("style", "foreignObject", "marker", "filter", "use", "switch", "image"))
            self.assertNotIn("style", el.attrib, f"<{tag}> has a style attribute")
            for k, v in el.attrib.items():
                if k == "content":
                    continue
                for bad in ("light-dark(", "var(", "url(#"):
                    self.assertNotIn(bad, v, f"{k} on <{tag}>")
    def test_the_board(self) -> None:
        self.check(board().to_svg())

    def test_every_corpus_case_that_renders(self) -> None:
        path = Path(__file__).resolve().parents[2] / "corpus" / "drawio" / "cases.json"
        done = 0
        for case in json.loads(path.read_text(encoding="utf-8"))["cases"]:
            out = case["expect"].get("svg", {}).get("output")
            if isinstance(out, str):
                self.check(out.encode())
                done += 1
        self.assertGreater(done, 20)


class TestTheGoldenSvg(unittest.TestCase):
    """The renderer's output for ``board()`` is pinned in ``tests/golden``. Set
    ``EXCALICORE_UPDATE_GOLDEN=1`` to rewrite it after a deliberate change."""

    def test_the_board_is_byte_for_byte_the_golden_file(self) -> None:
        import os
        path = Path(__file__).parent / "golden" / "board.drawio.svg"
        got = board().to_svg()
        if os.environ.get("EXCALICORE_UPDATE_GOLDEN"):
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(got)
        self.assertEqual(got, path.read_bytes())

    def test_the_content_attribute_round_trips_to_the_model(self) -> None:
        d = board()
        svg = ET.fromstring(d.to_svg())
        again = ET.fromstring(svg.get("content"))
        self.assertEqual(ET.tostring(again), ET.tostring(d.to_mxfile()))
        self.assertEqual(set(cells(again)), set(cells(d.to_mxfile())))


class TestCorpus(unittest.TestCase):
    """``corpus/drawio/cases.json`` holds what this module wrote, generated by
    ``tools/gen_corpus_drawio.py`` and shared with the TypeScript half, which
    must write the same text. This reloads it and checks Python still does."""

    def test_every_case_is_written_byte_for_byte(self) -> None:
        path = Path(__file__).resolve().parents[2] / "corpus" / "drawio" / "cases.json"
        cases = json.loads(path.read_text(encoding="utf-8"))["cases"]
        self.assertGreaterEqual(len(cases), 40)
        for case in cases:
            with self.subTest(case["name"]):
                spec = case["diagram"]
                kw = {"font_family": spec["fontFamily"]} if "fontFamily" in spec else {}
                d = drawio.Diagram(spec["name"], **kw)
                expect = case["expect"]
                if "buildError" in expect:
                    for cell in spec["cells"][:-1]:
                        self.apply(d, cell)
                    with self.assertRaises(Exception) as caught:
                        self.apply(d, spec["cells"][-1])
                    self.assertEqual(type(caught.exception).__name__,
                                     expect["buildError"]["type"])
                    self.assertEqual(str(caught.exception), expect["buildError"]["message"])
                    continue
                for cell in spec["cells"]:
                    self.apply(d, cell)
                svg_kw = case.get("svgOptions", {})
                self.assertEqual(self.outcome(d.to_drawio), expect["drawio"])
                self.assertEqual(self.outcome(lambda: d.to_svg(**svg_kw)), expect["svg"])
                self.assertEqual(list(d.bounds()), expect["bounds"])

    @staticmethod
    def outcome(fn) -> dict:
        try:
            return {"output": fn().decode("utf-8")}
        except Exception as e:  # noqa: BLE001
            return {"error": {"type": type(e).__name__, "message": str(e)}}

    @staticmethod
    def apply(d: drawio.Diagram, c: dict) -> None:
        if c["op"] == "container":
            d.container(c["id"], c["label"], tuple(c["box"]),
                        parent=c.get("parent"), style=c.get("style"))
        elif c["op"] == "vertex":
            kw = {"shape": c["shape"]} if "shape" in c else {}
            d.vertex(c["id"], c["lines"], tuple(c["box"]),
                     parent=c.get("parent"), style=c.get("style"), **kw)
        else:
            d.edge(c["id"], c["source"], c["target"], c["points"], c.get("lines", ()),
                   label_at=c.get("labelAt"), style=c.get("style"))


if __name__ == "__main__":
    unittest.main()


class TestRendererRobustness(unittest.TestCase):
    """Behaviours the Codex review of the SVG renderer asked to pin."""

    def test_label_at_moves_the_label(self) -> None:
        def svg(spot):
            d = drawio.Diagram("t")
            d.vertex("a", ["A"], (0, 0, 60, 40))
            d.vertex("b", ["B"], (300, 0, 60, 40))
            d.edge("e", "a", "b", [(60, 20), (300, 20)], ["LBLX"], label_at=spot)
            return d.to_svg().decode()
        self.assertNotEqual(svg((150, 30)), svg((150, 600)))

    def test_non_finite_numbers_never_reach_the_svg(self) -> None:
        d = drawio.Diagram("t")
        d.vertex("a", ["A"], (0, 0, 60, 40), style={"fontSize": "NaN", "strokeWidth": "NaN"})
        d.vertex("b", ["B"], (float("nan"), 0, float("inf"), 40))
        out = d.to_svg().decode().lower()
        for bad in ("nan", "inf\"", "infinity"):
            self.assertNotIn(bad, out.replace(" content=", " c=").split(" c=")[0])

    @staticmethod
    def _edge_svg(style: str, margin: float = 0) -> str:
        model = ET.fromstring(
            '<mxfile><diagram><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
            f'<mxCell id="e" style="{style}" edge="1" parent="1"><mxGeometry relative="1" as="geometry">'
            '<mxPoint x="0" y="30" as="sourcePoint"/><mxPoint x="100" y="30" as="targetPoint"/>'
            '</mxGeometry></mxCell></root></mxGraphModel></diagram></mxfile>')
        from excalicore import drawio_svg
        return drawio_svg.render(model, margin=margin).decode()

    def test_a_lone_horizontal_edge_has_a_viewport(self) -> None:
        root = ET.fromstring(self._edge_svg("html=1;"))
        self.assertGreater(float(root.get("height", "0").rstrip("px")), 0)

    def test_arrowheads_stay_inside_the_viewbox(self) -> None:
        root = ET.fromstring(self._edge_svg("endSize=100;endArrow=classic;"))
        _, y0, _, h = (float(v) for v in root.get("viewBox").split())
        self.assertLess(y0, 0)
        self.assertGreater(y0 + h, 60)

    def test_deep_nesting_does_not_recurse(self) -> None:
        d = drawio.Diagram("t")
        parent = None
        for i in range(1500):
            d.container(f"c{i}", "c", (i, i, 4000 - 2 * i, 4000 - 2 * i), parent=parent)
            parent = f"c{i}"
        ET.fromstring(d.to_svg())

    def test_alpha_colours_become_svg_1_1_paint_and_opacity(self) -> None:
        d = drawio.Diagram("t")
        d.vertex("a", ["A"], (0, 0, 60, 40), style={"fillColor": "rgba(255,0,0,0.3)",
                                                    "strokeColor": "#0000ff80"})
        root = ET.fromstring(d.to_svg())
        shape = [e for e in root.iter() if e.get("fill") == "#ff0000"]
        self.assertTrue(shape)
        self.assertAlmostEqual(float(shape[0].get("fill-opacity")), 0.3, places=2)
        for e in root.iter():
            for k, v in e.attrib.items():
                if k != "content":
                    self.assertNotIn("rgba", v)

    def test_unknown_marker_is_not_substituted(self) -> None:
        def head(kind):
            root = ET.fromstring(self._edge_svg(f"endArrow={kind};"))
            return [(e.tag, sorted((k, v) for k, v in e.attrib.items() if k != "content"))
                    for e in root.iter()]
        self.assertNotEqual(head("ERmany"), head("classic"))
        self.assertNotEqual(head("ERmany"), head("ERoneToMany"))
        self.assertEqual(len(head("noSuchMarkerKind")), len(head("none")))


class TestReviewTwoReproducers(unittest.TestCase):
    """The reproducers of the second Codex pass, each checked against numbers draw.io gives."""

    @staticmethod
    def render(cells: str, margin: float = 0) -> str:
        from excalicore import drawio_svg
        model = ET.fromstring('<mxfile><diagram><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
                              + cells + '</root></mxGraphModel></diagram></mxfile>')
        return drawio_svg.render(model, margin=margin).decode()

    @staticmethod
    def v(i, style, x, y, w, h, parent="1", extra="", attrs="", rel=False, val=""):
        r = ' relative="1"' if rel else ""
        return (f'<mxCell id="{i}" value="{val}" style="{style}" vertex="1" parent="{parent}"{attrs}>'
                f'<mxGeometry{r} x="{x}" y="{y}" width="{w}" height="{h}" as="geometry">{extra}</mxGeometry></mxCell>')

    @staticmethod
    def e(i, style, src, tgt):
        return (f'<mxCell id="{i}" style="{style}" edge="1" parent="1" source="{src}" target="{tgt}">'
                '<mxGeometry relative="1" as="geometry"/></mxCell>')

    def test_source_port_routes_from_the_port(self) -> None:
        v = self.v
        svg = self.render(
            v("p", "rounded=0;", 0, 0, 200, 100)
            + v("q", "rounded=0;", 1, 0.25, 10, 10, parent="p", rel=True, extra='<mxPoint x="-5" y="-5" as="offset"/>')
            + v("t", "rounded=0;", 300, 0, 100, 60)
            + self.e("e", "edgeStyle=none;endArrow=none;sourcePort=q;", "p", "t"))
        # from the port's right side (x = 205), not from the parent's edge (x = 200, y = 42); the exact
        # numbers against draw.io's own export are in corpus/drawio/refs/port-terminals
        start = re.search(r' d="M ([\d.]+) ([\d.]+)', svg)
        self.assertEqual(float(start.group(1)), 205.0)
        self.assertAlmostEqual(float(start.group(2)), 25.45, places=1)

    def test_a_missing_port_falls_back_to_the_terminal(self) -> None:
        v = self.v
        svg = self.render(v("p", "rounded=0;", 0, 0, 200, 100) + v("t", "rounded=0;", 300, 0, 100, 60)
                          + self.e("e", "edgeStyle=none;endArrow=none;sourcePort=nothere;", "p", "t"))
        self.assertIn("M 200 ", svg)

    def test_triangle_perimeter_terminals(self) -> None:
        v = self.v
        for style in ("triangle;", "shape=triangle;perimeter=trianglePerimeter;"):
            svg = self.render(v("a", style, 0, 0, 100, 60) + v("b", "rounded=0;", 200, -20, 100, 60)
                              + self.e("e", "edgeStyle=none;endArrow=none;", "a", "b"))
            self.assertIn("M 87.5 26.25 L 200 15", svg, style)

    def test_hexagon_perimeters_leave_the_slanted_side(self) -> None:
        v = self.v
        for per in ("hexagonPerimeter", "hexagonPerimeter2"):
            svg = self.render(v("a", f"shape=hexagon;perimeter={per};", 0, 0, 100, 60)
                              + v("b", "rounded=0;", 200, -60, 100, 60)
                              + self.e("e", "edgeStyle=none;endArrow=none;", "a", "b"))
            start = re.search(r'd="M ([\d.]+) ([\d.]+)', svg)
            x, y = float(start.group(1)), float(start.group(2))
            self.assertTrue(75 < x < 100 and 0 <= y <= 30, (per, x, y))       # on the upper right slant

    def test_hidden_terminal_goes_to_its_visible_parent(self) -> None:
        v = self.v
        svg = self.render(v("p", "rounded=0;", 0, 0, 100, 60) + v("c", "rounded=0;", 10, 10, 30, 40, parent="p", attrs=' visible="0"')
                          + v("t", "rounded=0;", 200, 0, 100, 60)
                          + self.e("e", "edgeStyle=none;endArrow=none;", "c", "t"))
        self.assertIn("M 100 30 L 200 30", svg)

    def test_a_terminal_under_a_hidden_ancestor_draws_no_edge(self) -> None:
        v = self.v
        svg = self.render(v("p", "rounded=0;", 0, 0, 100, 60) + v("h", "rounded=0;", 10, 10, 60, 40, parent="p", attrs=' visible="0"')
                          + v("c", "rounded=0;", 5, 5, 20, 20, parent="h") + v("t", "rounded=0;", 200, 0, 100, 60)
                          + self.e("e", "edgeStyle=none;endArrow=none;", "c", "t"))
        self.assertNotIn("M 100 30", svg)
        self.assertEqual(len([d for d in re.findall(r' d="([^"]*)"', svg)]), 0)

    def test_filled_arrowhead_takes_fill_opacity(self) -> None:
        def head(op):
            svg = self.render('<mxCell id="e" style="endArrow=classic;fillOpacity=%s;" edge="1" parent="1"><mxGeometry relative="1" as="geometry">'
                              '<mxPoint x="0" y="0" as="sourcePoint"/><mxPoint x="100" y="0" as="targetPoint"/></mxGeometry></mxCell>' % op)
            return [m for m in re.findall(r"<path[^>]*>", svg) if 'fill="none"' not in m][0]
        self.assertIn('fill-opacity="0"', head(0))
        self.assertIn('fill-opacity="0.5"', head(50))
        self.assertNotIn("fill-opacity", head(100))

    def test_arc_markers_stay_inside_the_viewbox(self) -> None:
        svg = self.render('<mxCell id="e" style="endArrow=sysMLProvInt;endSize=100;" edge="1" parent="1"><mxGeometry relative="1" as="geometry">'
                          '<mxPoint x="0" y="0" as="sourcePoint"/><mxPoint x="10" y="0" as="targetPoint"/></mxGeometry></mxCell>', margin=20)
        x0 = float(re.search(r'viewBox="(-?\d+)', svg).group(1))
        self.assertLessEqual(x0, -61)     # the semicircle (radius corrected to 51) reaches x = -41, plus the margin

    def test_font_colour_alpha_is_kept(self) -> None:
        svg = self.render(self.v("a", "rounded=0;html=0;fontColor=#ff000040;", 0, 0, 100, 40, val="Hi"))
        t = re.search(r"<text[^>]*>", svg).group(0)
        self.assertIn('fill="#ff0000"', t)
        self.assertRegex(t, r'fill-opacity="0\.25"')

    def test_swimlane_body_has_its_own_alpha(self) -> None:
        svg = self.render(self.v("s", "swimlane;startSize=24;fillColor=rgba(0,0,255,0.2);swimlaneFillColor=#ff0000;", 0, 0, 100, 80))
        paths = re.findall(r"<path[^>]*>", svg)
        head = [p for p in paths if 'fill="#0000ff"' in p][0]
        body = [p for p in paths if 'fill="#ff0000"' in p][0]
        self.assertIn('fill-opacity="0.2"', head)
        self.assertNotIn("fill-opacity", body)
        svg = self.render(self.v("s", "swimlane;startSize=24;swimlaneFillColor=rgba(255,0,0,0.2);", 0, 0, 100, 80))
        self.assertIn('fill-opacity="0.2"', [p for p in re.findall(r"<path[^>]*>", svg) if 'fill="#ff0000"' in p][0])

    def test_rounded_triangle_is_rounded(self) -> None:
        sharp = self.render(self.v("t", "triangle;", 0, 0, 80, 60))
        rounded = self.render(self.v("t", "triangle;rounded=1;", 0, 0, 80, 60))
        self.assertNotEqual(sharp, rounded)
        self.assertRegex(rounded, r' d="M[^"]*[QC]')

    def test_swimlane_absolute_arc_size(self) -> None:
        svg = self.render(self.v("s", "swimlane;rounded=1;startSize=40;absoluteArcSize=1;arcSize=4;", 0, 0, 100, 80))
        self.assertRegex(svg.replace(" ", ""), r"M100,40L100,2Q100,0,?98,0")

    def test_c4_frames_follow_the_paint_properties(self) -> None:
        for shape in ("mxgraph.c4.webBrowserContainer2", "mxgraph.c4.mobileDeviceContainer"):
            svg = self.render(self.v("a", f"shape={shape};fillOpacity=0;strokeOpacity=0;strokeWidth=5;dashed=1;", 0, 0, 200, 120))
            body = svg.split("<g transform")[1]
            self.assertIn('stroke-width="5"', body, shape)
            self.assertIn('stroke-dasharray="15 15"', body, shape)
            self.assertIn('stroke-opacity="0"', body, shape)
            self.assertIn('fill-opacity="0"', body, shape)
        svg = self.render(self.v("a", "shape=mxgraph.c4.webBrowserContainer2;strokeColor=rgba(1,2,3,0.4);strokeColor2=#ff000080;", 0, 0, 200, 120))
        self.assertIn('fill="#010203"', svg)
        self.assertIn('fill-opacity="0.4"', svg)
        self.assertIn('stroke="#ff0000"', svg)
        self.assertIn('stroke-opacity="0.5"', svg)

    def test_unregistered_c4_name_is_a_plain_rectangle(self) -> None:
        svg = self.render(self.v("a", "shape=mxgraph.c4.mobileDeviceContainer2;fillColor=#23a2d9;", 0, 0, 80, 140))
        self.assertEqual(len(re.findall(r"<(?:rect|path|ellipse)", svg.split("<g transform")[1])), 1)


class TestReviewThreeReproducers(unittest.TestCase):
    """The reproducers of the third Codex pass (the class sweeps behind them are in test_drawio_refs)."""

    render = staticmethod(TestReviewTwoReproducers.render)
    v = staticmethod(TestReviewTwoReproducers.v)
    e = staticmethod(TestReviewTwoReproducers.e)

    def test_overall_opacity_multiplies_into_each_paint(self) -> None:
        style = "shape=mxgraph.c4.webBrowserContainer2;strokeColor=#ff0000;fillColor=#0000ff;opacity=50;"
        svg = self.render(self.v("a", style, 0, 0, 200, 120))
        body = svg.split("<g transform")[1]
        self.assertNotIn("<g opacity", body)
        self.assertIn('fill-opacity="0.5"', body)
        grouped = self.render(self.v("a", style + "opacityGroup=1;", 0, 0, 200, 120))
        self.assertIn("<g opacity=\"0.5\"", grouped)

    def test_opacity_reaches_every_painter(self) -> None:
        for shape in ("rounded=0;", "ellipse;", "rhombus;", "triangle;", "shape=hexagon;", "shape=cylinder3;",
                      "shape=mxgraph.c4.person2;", "shape=mxgraph.c4.mobileDeviceContainer;", "shape=note;",
                      "shape=doubleEllipse;", "shape=umlActor;", "swimlane;", "shape=mxgraph.archimate3.application;"):
            svg = self.render(self.v("a", shape + "opacity=40;fillColor=#0000ff;strokeColor=#ff0000;", 0, 0, 120, 80))
            body = svg.split("<g transform")[1]
            self.assertNotIn("<g opacity", body, shape)
            self.assertIn("opacity=\"0.4\"", body, shape)

    def test_hexagon_sizes(self) -> None:
        def pts(style):
            svg = self.render(self.v("a", style, 0, 0, 100, 60))
            return re.search(r' d="M ?([\d.]+),([\d.]+)L([\d.]+)', svg.replace(" L", "L")) or \
                re.search(r'points="([\d.]+),([\d.]+) ([\d.]+)', svg)
        # the first corner is (inset, 0)
        for style, inset in (("shape=hexagon;fixedSize=1;", 20), ("shape=hexagon;size=0.75;", 75),
                             ("shape=hexagon;size=2;", 100), ("shape=hexagon;", 25),
                             ("shape=hexagon;fixedSize=1;size=80;", 50)):
            m = pts(style)
            self.assertIsNotNone(m, style)
            self.assertEqual(float(m.group(1)), inset, style)

    def test_overflow_hidden_leaves_out_what_does_not_fit(self) -> None:
        label = "one&lt;br&gt;two&lt;br&gt;three&lt;br&gt;four&lt;br&gt;five"
        style = "html=1;whiteSpace=wrap;rounded=0;"
        hidden = self.render(self.v("a", style + "overflow=hidden;", 0, 0, 100, 30, val=label))
        shown = self.render(self.v("a", style + "overflow=visible;", 0, 0, 100, 30, val=label))
        ys = lambda svg: [float(y) for y in re.findall(r"<text[^>]* y=\"(-?[\d.]+)\"", svg)]
        self.assertEqual(len(ys(shown)), 5)
        self.assertLess(len(ys(hidden)), 5)
        self.assertTrue(all(0 <= y <= 30.5 for y in ys(hidden)), ys(hidden))
        self.assertNotIn("clipPath", hidden)             # Word cannot be trusted with one

    def test_overflow_hidden_shortens_a_line_that_is_too_wide(self) -> None:
        svg = self.render(self.v("a", "html=0;rounded=0;overflow=hidden;", 0, 0, 60, 30, val="A very long unwrapped label"))
        t = re.search(r"<text[^>]*>([^<]*)</text>", svg).group(1)
        self.assertTrue(0 < len(t) < len("A very long unwrapped label"), t)

    def test_edge_label_alignment_and_spacing(self) -> None:
        def anchor_x(style):
            svg = self.render('<mxCell id="e" value="Some longer edge label" style="html=0;endArrow=none;%s" edge="1" parent="1">'
                              '<mxGeometry relative="1" as="geometry"><mxPoint x="0" y="0" as="sourcePoint"/>'
                              '<mxPoint x="200" y="0" as="targetPoint"/></mxGeometry></mxCell>' % style)
            m = re.search(r'<text x="([\d.-]+)" y="([\d.-]+)" text-anchor="(\w+)"', svg)
            return float(m.group(1)), m.group(3)
        self.assertEqual(anchor_x("align=left;")[1], "start")
        self.assertEqual(anchor_x("align=right;")[1], "end")
        self.assertEqual(anchor_x("")[1], "middle")
        self.assertEqual(anchor_x("align=left;spacingLeft=12;")[0], anchor_x("align=left;")[0] + 12)

    def test_plain_text_label_wraps_like_draw_io(self) -> None:
        # draw.io wraps html=0 text when whiteSpace=wrap (its export draws it in a foreignObject): this is
        # what the reference export of such a cell shows, so the plain-text label wraps here too
        svg = self.render(self.v("a", "html=0;whiteSpace=wrap;rounded=0;", 0, 0, 100, 60, val="Alpha Bravo Charlie"))
        self.assertEqual(len(re.findall(r"<text", svg)), 2)

    def test_label_background_and_border_keep_their_alpha(self) -> None:
        svg = self.render(self.v("a", "rounded=0;labelBackgroundColor=#ff000040;labelBorderColor=rgba(0,0,255,0.2);",
                                 0, 0, 100, 40, val="Hi"))
        rects = re.findall(r"<rect[^>]*>", svg)
        self.assertTrue(any('fill="#ff0000"' in r and 'fill-opacity="0.25"' in r for r in rects), rects)
        self.assertTrue(any('stroke="#0000ff"' in r and 'stroke-opacity="0.2"' in r for r in rects), rects)
        edge = self.render('<mxCell id="e" value="Hi" style="html=0;endArrow=none;labelBackgroundColor=#ff000040;" edge="1" parent="1">'
                           '<mxGeometry relative="1" as="geometry"><mxPoint x="0" y="0" as="sourcePoint"/>'
                           '<mxPoint x="100" y="0" as="targetPoint"/></mxGeometry></mxCell>')
        self.assertIn('fill-opacity="0.25"', edge)

    def test_named_styles_add_their_defaults(self) -> None:
        svg = self.render(self.v("a", "swimlane;html=0;", 0, 0, 100, 60, val="Lane"))
        self.assertIn('font-weight="bold"', svg)
        svg = self.render(self.v("a", "text;html=0;", 0, 0, 100, 60, val="Left"))
        self.assertIn('text-anchor="start"', svg)

    def test_malformed_numbers_never_drop_the_cell(self) -> None:
        svg = self.render(self.v("a", "rounded=0;strokeWidth=-2;fillColor=rgb(.,0,0);dashed=1;dashPattern=-2 3;", 0, 0, 50, 30, val="x"))
        self.assertIn("<rect", svg)
        self.assertIn(">x<", svg)
        self.assertNotRegex(svg, r'stroke-width="-')
        self.assertNotRegex(svg, r'stroke-dasharray="[^"]*-')
        edge = self.render('<mxCell id="e" style="dashed=1;dashPattern=-2 3;strokeWidth=-3;" edge="1" parent="1"><mxGeometry relative="1" as="geometry">'
                           '<mxPoint x="0" y="0" as="sourcePoint"/><mxPoint x="100" y="0" as="targetPoint"/></mxGeometry></mxCell>')
        self.assertNotRegex(edge, r'(stroke-width|stroke-dasharray)="[^"]*-')

    def test_malformed_trees_terminate(self) -> None:
        import time
        t0 = time.time()
        svg = self.render(self.v("1", "rounded=0;", 0, 0, 50, 30, parent="1"))      # a cell that is its own parent
        svg2 = self.render(self.v("a", "rounded=0;", 0, 0, 5, 5, parent="b") + self.v("b", "rounded=0;", 0, 0, 5, 5, parent="a"))
        self.assertLess(time.time() - t0, 5)
        self.assertIn("<svg", svg)
        self.assertIn("<svg", svg2)


class TestReviewFourReproducers(unittest.TestCase):
    render = staticmethod(TestReviewTwoReproducers.render)
    v = staticmethod(TestReviewTwoReproducers.v)
    e = staticmethod(TestReviewTwoReproducers.e)

    def test_clipped_text_does_not_stretch_the_picture(self) -> None:
        d = drawio.Diagram("overflow")
        d.vertex("v", ["line"] * 100, (0, 0, 100, 30), style={"overflow": "hidden"})
        svg = d.to_svg(margin=0).decode()
        vb = [float(t) for t in re.search(r'viewBox="([^"]*)"', svg).group(1).split()]
        self.assertLess(vb[3], 40, vb)
        self.assertLess(len(re.findall(r"<text", svg)), 5)

    def test_outside_captions_ignore_the_shapes_own_label_bounds(self) -> None:
        def base(style):
            svg = self.render(self.v("a", "html=0;verticalLabelPosition=bottom;verticalAlign=top;" + style, 0, 0, 100, 60, val="Caption"))
            return float(re.search(r'<text[^>]* y="([\d.-]+)"', svg).group(1))
        plain = base("rounded=0;")
        for style in ("shape=cylinder3;boundedLbl=1;size=15;", "shape=mxgraph.c4.person2;", "swimlane;startSize=24;",
                      "shape=doubleEllipse;", "shape=mxgraph.c4.mobileDeviceContainer;boundedLbl=1;"):
            self.assertAlmostEqual(base(style), plain, delta=0.5, msg=style)
        svg = self.render(self.v("a", "html=0;swimlane;startSize=24;labelPosition=right;align=left;", 0, 0, 100, 60, val="Caption"))
        self.assertGreater(float(re.search(r'<text[^>]* x="([\d.-]+)"', svg).group(1)), 100)

    def test_overflow_clip_follows_draw_io_for_outside_labels_with_spacing(self) -> None:
        # draw.io's clip for this label is (88, 8, 104, 24); the caption is 106.7 wide and ends at 190, so
        # only a sliver of the A falls outside it: the A stays (draw.io shows most of it)
        svg = self.render(self.v("a", "html=0;labelPosition=right;align=right;spacing=10;overflow=hidden;", 0, 0, 100, 40,
                                 val="Alpha Bravo Charlie"))
        self.assertIn(">Alpha Bravo Charlie<", svg)
        wide = self.render(self.v("a", "html=0;labelPosition=right;align=right;spacing=10;overflow=hidden;", 0, 0, 100, 40,
                                  val="Alpha Bravo Charlie and a good deal more"))
        self.assertNotIn(">Alpha Bravo Charlie and a good deal more<", wide)

    def test_legacy_bpmn_gateway_is_drawn(self) -> None:
        for style in ("background=gateway;outline=none;symbol=general;", "background=gateway;symbol=exclusiveGw;",
                      "background=gateway;outline=none;symbol=parallelGw;", "background=gateway;symbol=complexGw;"):
            svg = self.render(self.v("a", "shape=mxgraph.bpmn.shape;" + style, 0, 0, 100, 60))
            self.assertIn("M 50 0 L 100 30 L 50 60 L 0 30 Z", svg, style)
        svg = self.render(self.v("a", "shape=mxgraph.bpmn.shape;background=gateway;symbol=exclusiveGw;", 0, 0, 100, 60))
        self.assertGreaterEqual(len(re.findall(r"<path", svg)), 2)           # the diamond and the cross

    def test_opacity_group_composites_template_shapes_and_connectors(self) -> None:
        for style in ("shape=mxgraph.bpmn.task2;taskMarker=user;", "shape=mxgraph.bpmn.event;outline=throwing;symbol=message;",
                      "shape=mxgraph.bpmn.gateway2;gwType=exclusive;", "shape=mxgraph.archimate3.application;appType=comp;"):
            plain = self.render(self.v("a", style + "opacity=50;", 0, 0, 100, 60))
            grouped = self.render(self.v("a", style + "opacity=50;opacityGroup=1;", 0, 0, 100, 60))
            self.assertNotIn("<g opacity", plain.split("<g transform")[1], style)
            self.assertIn('<g opacity="0.5"', grouped, style)
            self.assertNotIn("fill-opacity", grouped.split("<g transform")[1], style)
        edge = lambda extra: self.render('<mxCell id="e" style="endArrow=classic;opacity=50;%s" edge="1" parent="1"><mxGeometry relative="1" as="geometry">'
                                         '<mxPoint x="0" y="0" as="sourcePoint"/><mxPoint x="100" y="0" as="targetPoint"/></mxGeometry></mxCell>' % extra)
        self.assertNotIn("<g opacity", edge(""))
        self.assertIn('<g opacity="0.5"', edge("opacityGroup=1;"))


class TestReviewFiveReproducers(unittest.TestCase):
    render = staticmethod(TestReviewTwoReproducers.render)
    v = staticmethod(TestReviewTwoReproducers.v)

    @staticmethod
    def widths(svg: str, tag: str = "path|ellipse|rect") -> list:
        return [float(m) for m in re.findall(r'<(?:%s)\b[^>]*?stroke-width="([\d.]+)"' % tag, svg)]

    def test_driver_outer_circle_keeps_draw_io_fixed_width(self) -> None:
        # mxArchiMate3Driver sets setStrokeWidth(2) for the ring: the style's strokeWidth=3 does not scale it
        for style in ("shape=mxgraph.archimate3.application;appType=driver;strokeWidth=3;",
                      "shape=mxgraph.archimate3.driver;strokeWidth=3;"):
            svg = self.render(self.v("a", style, 0, 0, 100, 60))
            self.assertIn(2.0, self.widths(svg), style)
            self.assertNotIn(6.0, self.widths(svg), style)
            self.assertIn(3.0, self.widths(svg), style)         # the spokes and the hub follow the style

    def test_relative_icon_widths_still_follow_the_style(self) -> None:
        one = self.widths(self.render(self.v("a", "shape=mxgraph.archimate3.application;appType=actor;", 0, 0, 100, 60)))
        three = self.widths(self.render(self.v("a", "shape=mxgraph.archimate3.application;appType=actor;strokeWidth=3;", 0, 0, 100, 60)))
        self.assertEqual([3 * w for w in one], three)

    def test_standalone_symbol_ink_is_the_stroke_colour(self) -> None:
        svg = self.render(self.v("a", "shape=mxgraph.archimate3.goal;strokeColor=#ff0000;", 0, 0, 100, 60))
        self.assertIn('fill="#ff0000" stroke="#ff0000"', svg)
        self.assertNotIn('fill="#000000"', svg.split("<g transform")[1])
        # its own alpha rides along; strokeOpacity does not touch an ink fill
        half = self.render(self.v("a", "shape=mxgraph.archimate3.goal;strokeColor=#ff000080;", 0, 0, 100, 60))
        self.assertRegex(half, r'fill="#ff000080"|fill="#ff0000"[^>]*fill-opacity="0\.5')
        so = self.render(self.v("a", "shape=mxgraph.archimate3.goal;strokeColor=#ff0000;strokeOpacity=50;", 0, 0, 100, 60))
        self.assertNotRegex(so, r'fill="#ff0000"[^>]*fill-opacity')
        # no stroke colour: the ink is black
        none = self.render(self.v("a", "shape=mxgraph.archimate3.goal;strokeColor=none;", 0, 0, 100, 60))
        self.assertIn('fill="#000000"', none)

    def test_application_icons_keep_black_ink(self) -> None:
        svg = self.render(self.v("a", "shape=mxgraph.archimate3.application;appType=driver;strokeColor=#ff0000;", 0, 0, 100, 60))
        self.assertIn('fill="#000000" stroke="#ff0000"', svg)

    def test_contract_lines_and_tech_outline_icons_follow_draw_io(self) -> None:
        svg = self.render(self.v("a", "shape=mxgraph.archimate3.contract;", 0, 0, 100, 60))
        self.assertEqual(len(re.findall(r'<path d="M0 \d+L100 \d+"', svg)), 2)
        tech = self.render(self.v("a", "shape=mxgraph.archimate3.tech;techType=facility;fillColor=#99ffff;", 0, 0, 100, 60))
        self.assertIn('fill="none"', tech.split("<g transform")[1].split("<path")[2])


class TestReviewSixReproducers(unittest.TestCase):
    render = staticmethod(TestReviewTwoReproducers.render)

    @staticmethod
    def route(vstyle: str, estyle: str, pts, extra_cells: str = "") -> list:
        from excalicore import drawio_svg
        pp = "".join(f'<mxPoint x="{a}" y="{b}"/>' for a, b in pts)
        arr = f'<Array as="points">{pp}</Array>' if pts else ""
        cells = (f'<mxCell id="v" value="" style="{vstyle}" vertex="1" parent="1"><mxGeometry x="0" y="0" width="100" height="60" as="geometry"/></mxCell>'
                 f'<mxCell id="e" style="{estyle}" edge="1" parent="1" source="v" target="v"><mxGeometry relative="1" as="geometry">{arr}</mxGeometry></mxCell>')
        model = ET.fromstring('<mxfile><diagram><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
                              + cells + '</root></mxGraphModel></diagram></mxfile>')
        page = drawio_svg._Page(drawio_svg._model_of(model), margin=0, background=None, label_at=None)
        page.render()
        return [tuple(round(v, 2) for v in p) for p in page._route(page.cells["e"])]

    def test_self_loop_with_one_control_point_is_a_loop(self) -> None:
        got = self.route("rounded=0;", "edgeStyle=orthogonalEdgeStyle;endArrow=open;", [(160, 30)])
        self.assertEqual(got, [(100, 20), (160, 20), (160, 40), (100, 40)])

    def test_self_loop_ends_follow_the_terminal_outline(self) -> None:
        ell = self.route("ellipse;", "endArrow=open;", [])
        self.assertEqual(len(ell), 4)
        for x, y in (ell[0], ell[-1]):          # on the ellipse, not on its bounding rectangle
            self.assertAlmostEqual(((x - 50) / 50) ** 2 + ((y - 30) / 30) ** 2, 1.0, places=3)
        rh = self.route("rhombus;", "endArrow=open;", [(160, 30)])
        for x, y in (rh[0], rh[-1]):
            self.assertAlmostEqual(abs(x - 50) / 50 + abs(y - 30) / 30, 1.0, places=3)

    def test_loop_selection_follows_is_loop_style_enabled(self) -> None:
        # two control points: no loop router, the ordinary edge style routes
        two = self.route("rounded=0;", "edgeStyle=orthogonalEdgeStyle;", [(160, 5), (200, 50)])
        self.assertNotEqual(two, self.route("rounded=0;", "edgeStyle=orthogonalEdgeStyle;", [(160, 5)]))
        # orthogonalLoop with a connection point on one end: not a loop either
        fixed = self.route("rounded=0;", "edgeStyle=orthogonalEdgeStyle;orthogonalLoop=1;exitX=1;exitY=0.25;exitDx=0;exitDy=0;", [(160, 30)])
        plain = self.route("rounded=0;", "edgeStyle=orthogonalEdgeStyle;", [(160, 30)])
        self.assertNotEqual(fixed, plain)

    def test_rounded_rhombus_rounds_its_corners(self) -> None:
        sharp = self.render(TestReviewTwoReproducers.v("a", "rhombus;rounded=0;arcSize=20;", 0, 0, 100, 60))
        rounded = self.render(TestReviewTwoReproducers.v("a", "rhombus;rounded=1;arcSize=20;", 0, 0, 100, 60))
        self.assertNotEqual(sharp, rounded)
        self.assertIn("<polygon", sharp)
        self.assertRegex(rounded, r'<path d="M[^"]*Q')
        flat = self.render(TestReviewTwoReproducers.v("a", "rhombus;rounded=1;arcSize=0;", 0, 0, 100, 60))
        self.assertNotRegex(flat, r"<path d=\"M[^\"]*Q")


class TestReviewSevenReproducers(unittest.TestCase):
    def test_edge_label_wraps_at_label_width(self) -> None:
        import re as _re
        d = drawio.Diagram("Edge label")
        d.vertex("a", [], (0, 0, 50, 40))
        d.vertex("b", [], (300, 0, 50, 40))
        d.edge("e", "a", "b", [(50, 20), (300, 20)], ["Sends data to service"],
               style={"whiteSpace": "wrap", "labelWidth": "120"})
        svg = d.to_svg().decode()
        self.assertEqual(len(_re.findall(r"<text", svg)), 1)
        self.assertIn("Sends data to service", svg)

    def test_edge_label_without_a_width_breaks_between_words_like_draw_io(self) -> None:
        # draw.io's export gives the label a 2 px box (geometry width 0 + 2)
        d = drawio.Diagram("Edge label")
        d.vertex("a", [], (0, 0, 50, 40))
        d.vertex("b", [], (300, 0, 50, 40))
        d.edge("e", "a", "b", [(50, 20), (300, 20)], ["Sends data to service"], style={"whiteSpace": "wrap"})
        svg = d.to_svg().decode()
        self.assertEqual(svg.count("<text"), 4)

    def test_edge_geometry_reports_the_wrapped_box(self) -> None:
        from excalicore import drawio_svg
        ds = []
        for style in ({"whiteSpace": "wrap", "labelWidth": "120"}, {"whiteSpace": "wrap"}):
            d = drawio.Diagram("Edge label")
            d.vertex("a", [], (0, 0, 50, 40))
            d.vertex("b", [], (300, 0, 50, 40))
            d.edge("e", "a", "b", [(50, 20), (300, 20)], ["Sends data to service"], style=style)
            page = drawio_svg._Page(drawio_svg._model_of(d.to_mxfile()), margin=0, background=None, label_at=None)
            page.render()
            ds.append(page.edge_geometry("e")[1])
        wide, narrow = ds
        self.assertGreater(wide[2], 90)
        self.assertLess(wide[3], 20)             # one line
        self.assertGreater(narrow[3], 40)         # four lines

    def test_native_cylinder_has_its_own_painter(self) -> None:
        d = drawio.Diagram("Store")
        d.vertex("v", [], (0, 0, 100, 60), style={"shape": "cylinder"})
        svg = d.to_svg().decode()
        self.assertIn("M0,12C0,-4 100,-4 100,12L100,48C100,64 0,64 0,48Z", svg)
        self.assertIn("M0,12C0,24 100,24 100,12", svg)
        b = drawio.Diagram("Store")
        b.vertex("v", [], (0, 0, 100, 60), shape="cylinder")      # the builder's own kind stays cylinder3
        self.assertNotEqual(b.to_svg(), d.to_svg())
        self.assertIn("C0,4.48", b.to_svg().decode())

    def test_negative_extents_never_reach_the_svg(self) -> None:
        import re as _re
        for geo in ((0, 0, -100, 60), (0, 0, 100, -60), (0, 0, -100, -60)):
            for shape in ("ellipse", "rect", "rhombus", "cylinder"):
                d = drawio.Diagram("g")
                d.vertex("v", ["Label"], geo, style={"shape": shape})
                self.assertIsNone(_re.search(r'\s(?:width|height|rx|ry)="-', d.to_svg().decode()), (geo, shape))
        from excalicore import drawio_svg
        m = ET.fromstring('<mxfile><diagram><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
                          '<mxCell id="v" value="L" style="ellipse;" vertex="1" parent="1"><mxGeometry x="0" y="0" width="-100" height="-60" as="geometry"/></mxCell>'
                          '</root></mxGraphModel></diagram></mxfile>')
        self.assertIsNone(_re.search(r'\s(?:width|height|rx|ry)="-', drawio_svg.render(m).decode()))


class TestReviewEightReproducers(unittest.TestCase):
    point = staticmethod(lambda pts, gx, gy, rel, off=(0.0, 0.0):
                         __import__("excalicore.drawio_svg", fromlist=["_Page"])._Page._label_point(pts, gx, gy, rel, off))

    def test_label_at_a_bend_takes_the_segment_after_it(self) -> None:
        # (0,0) -> (100,0) -> (100,100), the label at the middle (the bend), 20 to the left of travel
        got = self.point([(0, 0), (100, 0), (100, 100)], 0, 20, True)
        self.assertEqual(tuple(round(v, 6) for v in got), (120.0, 0.0))

    def test_label_position_uses_rounded_cumulative_distances(self) -> None:
        pts = [(0, 0), (10.4, 0), (10.4, 10)]
        a = self.point(pts, -1, 0, True)
        self.assertEqual(a, (0.0, 0.0))
        # the distance round(.5 * 20.4) = 10 is not below the rounded first length (round(10.4) = 10), so
        # the second segment is taken although the distance lies 0.4 before it: draw.io's own quirk
        b = self.point(pts, 0, 0, True)
        self.assertAlmostEqual(b[0], 10.4, places=6)
        self.assertAlmostEqual(b[1], -0.4, places=6)

    def test_non_relative_label_is_centred_on_the_ends(self) -> None:
        got = self.point([(0, 0), (300, 0), (300, 200), (0, 200)], 0, 0, False)
        self.assertEqual(got, (0.0, 100.0))
        off = self.point([(0, 0), (300, 0), (300, 200), (0, 200)], 0, 0, False, (5.0, -7.0))
        self.assertEqual(off, (5.0, 93.0))

    def test_enriched_non_relative_geometry_places_the_label_so(self) -> None:
        from excalicore import drawio_svg
        m = ET.fromstring(
            '<mxfile><diagram><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
            '<mxCell id="e" value="N" style="html=0;endArrow=none;" edge="1" parent="1"><mxGeometry as="geometry">'
            '<mxPoint x="0" y="0" as="sourcePoint"/><mxPoint x="0" y="200" as="targetPoint"/>'
            '<Array as="points"><mxPoint x="300" y="0"/><mxPoint x="300" y="200"/></Array></mxGeometry></mxCell>'
            '</root></mxGraphModel></diagram></mxfile>')
        page = drawio_svg._Page(drawio_svg._model_of(m), margin=0, background=None, label_at=None)
        page.render()
        pts = page._route(page.cells["e"])
        self.assertEqual(tuple(round(v, 2) for v in page._label_centre(page.cells["e"], pts)), (0.0, 100.0))


class TestReviewNineReproducers(unittest.TestCase):
    @staticmethod
    def baselines(svg: str) -> list:
        import re as _re
        return [float(v) for v in _re.findall(r'<text[^>]* y="([\d.]+)"', svg)]

    @staticmethod
    def labelled(lines, **kw):
        d = drawio.Diagram("Labels")
        d.vertex("a", [], (0, 0, 50, 40))
        d.vertex("b", [], (300, 0, 50, 40))
        d.edge("e", "a", "b", [(50, 20), (300, 20)], lines, style={"fontSize": "12"}, **kw)
        return d

    def test_label_at_y_is_the_first_baseline(self) -> None:
        d = self.labelled(["Label", "Technology", "[STRIDE]"], label_at=(150, 100))
        self.assertEqual(self.baselines(d.to_svg().decode()), [100.0, 114.4, 128.8])
        one = self.labelled(["Label"], label_at=(150, 100))
        self.assertEqual(self.baselines(one.to_svg().decode()), [100.0])

    def test_label_at_is_the_label_middle_x(self) -> None:
        import re as _re
        svg = self.labelled(["Label"], label_at=(150, 100)).to_svg().decode()
        self.assertEqual(_re.findall(r'<text[^>]* x="([\d.]+)"', svg), ["150"])

    def test_a_passed_mxfile_places_labels_by_its_own_geometry(self) -> None:
        d = self.labelled(["Label"], label_at=(150, 100))
        tree = d.to_mxfile()
        geo = tree.find(".//mxCell[@id='e']/mxGeometry")
        geo.set("x", "0.5")
        geo.set("y", "0")
        pinned = self.baselines(d.to_svg(mxfile=tree).decode())
        from excalicore import drawio_svg
        own = self.baselines(drawio_svg.render(tree).decode())
        self.assertEqual(pinned, own)
        self.assertNotEqual(pinned, [100.0])
        # an edge the file leaves at draw.io's default still takes the builder's place
        plain = self.labelled(["Label"], label_at=(150, 100))
        self.assertEqual(self.baselines(plain.to_svg(mxfile=plain.to_mxfile()).decode()), [100.0])

    def test_hidden_terminal_clears_edge_and_label_even_with_stored_points(self) -> None:
        d = drawio.Diagram("Hidden")
        d.vertex("a", ["hidden"], (0, 0, 100, 60))
        d.vertex("b", ["visible"], (200, 0, 100, 60))
        d.edge("e", "a", "b", [(100, 30), (200, 30)], ["flow"])
        tree = d.to_mxfile()
        tree.find(".//mxCell[@id='a']").set("visible", "0")
        svg = d.to_svg(mxfile=tree).decode()
        import re as _re
        shown = _re.sub(r' content="[^"]*"', "", svg)
        self.assertNotIn("flow", shown)
        self.assertNotIn("<path", shown)
        self.assertIn("visible", shown)
        # an end that names nothing keeps its point
        d2 = drawio.Diagram("Loose")
        d2.vertex("b", ["visible"], (200, 0, 100, 60))
        t2 = d2.to_mxfile()
        root = t2.find(".//root")
        ET.SubElement(root, "mxCell", id="x", value="kept", style="html=0;", edge="1", parent="1", target="b")
        g = ET.SubElement(root.find("mxCell[@id='x']"), "mxGeometry", {"relative": "1", "as": "geometry"})
        ET.SubElement(g, "mxPoint", {"x": "20", "y": "30", "as": "sourcePoint"})
        shown2 = _re.sub(r' content="[^"]*"', "", d2.to_svg(mxfile=t2).decode())
        self.assertIn("kept", shown2)

    def test_native_cylinder_size_is_a_fraction_of_the_height(self) -> None:
        import re as _re
        for size, cap in (("0.15", 9), ("0.5", 30), ("0", 0), ("2", 60), ("-1", 0)):
            d = drawio.Diagram("c")
            d.vertex("v", [], (0, 0, 100, 60), style={"shape": "cylinder", "size": size})
            svg = d.to_svg().decode()
            self.assertIn(f"M0,{cap}C", svg, size)

    def test_swimlane_line_switches_the_divider_off(self) -> None:
        def divider(extra):
            d = drawio.Diagram("s")
            d.vertex("v", [], (0, 0, 200, 100), style=dict({"shape": "swimlane", "startSize": "24"}, **extra))
            return "M0,24L200,24" in d.to_svg().decode()
        self.assertTrue(divider({}))
        self.assertTrue(divider({"swimlaneLine": "1"}))
        self.assertFalse(divider({"swimlaneLine": "0"}))


class TestReviewTenReproducers(unittest.TestCase):
    @staticmethod
    def labelled():
        d = drawio.Diagram("C4")
        d.vertex("a", [], (0, 0, 50, 40))
        d.vertex("b", [], (300, 0, 50, 40))
        d.edge("e", "a", "b", [(50, 20), (300, 20)], ["Calls"], label_at=(175, 100), style={"fontSize": "10"})
        return d

    @staticmethod
    def texts(svg):
        import re as _re
        return _re.findall(r'<text[^>]* x="([\d.]+)" y="([\d.]+)"', svg)

    def test_object_wrapped_edge_keeps_its_own_label_geometry(self) -> None:
        from excalicore import drawio_svg
        d = self.labelled()
        tree = d.to_mxfile()
        root = tree.find(".//root")
        edge = root.find("mxCell[@id='e']")
        edge.find("mxGeometry").set("x", "-0.5")
        root.remove(edge)
        edge.attrib.pop("id")
        obj = ET.SubElement(root, "object", id="e", label="<b>Calls</b>")
        obj.append(edge)
        self.assertEqual(self.texts(d.to_svg(mxfile=tree).decode()), self.texts(drawio_svg.render(tree).decode()))
        # and an <object>-wrapped edge the file leaves at the default still takes label_at
        d2 = self.labelled()
        t2 = d2.to_mxfile()
        r2 = t2.find(".//root")
        e2 = r2.find("mxCell[@id='e']")
        r2.remove(e2)
        e2.attrib.pop("id")
        ET.SubElement(r2, "object", id="e", label="Calls").append(e2)
        import re as _re
        self.assertEqual(_re.findall(r'<text[^>]* y="([\d.]+)"', d2.to_svg(mxfile=t2).decode()), ["100"])

    def test_children_of_a_cleared_edge_are_not_drawn(self) -> None:
        import re as _re
        d = drawio.Diagram("Class")
        d.vertex("a", [], (0, 0, 100, 60))
        d.vertex("b", [], (200, 0, 100, 60))
        d.edge("e", "a", "b", [(100, 30), (200, 30)], ["link"])
        tree = d.to_mxfile()
        m = ET.SubElement(tree.find(".//root"), "mxCell", id="m", value="0..*", vertex="1", parent="e",
                          style="html=1;align=center;verticalAlign=middle;fontSize=11;")
        ET.SubElement(m, "mxGeometry", {"relative": "1", "x": "0", "as": "geometry"})
        shown = lambda: _re.sub(r' content="[^"]*"', "", d.to_svg(mxfile=tree).decode())
        self.assertIn("0..*", shown())
        tree.find(".//mxCell[@id='a']").set("visible", "0")
        self.assertNotIn("0..*", shown())
        self.assertNotIn("link", shown())


class TestReviewElevenReproducers(unittest.TestCase):
    def test_explicit_zero_label_geometry_is_authored(self) -> None:
        import re as _re
        from excalicore import drawio_svg
        d = drawio.Diagram("C4")
        d.vertex("a", [], (0, 80, 50, 40))
        d.vertex("b", [], (300, 80, 50, 40))
        d.edge("e", "a", "b", [(50, 100), (300, 100)], ["Calls"], label_at=(175, 74), style={"fontSize": "10"})
        tree = d.to_mxfile()
        geo = tree.find(".//mxCell[@id='e']/mxGeometry")
        self.assertIsNone(geo.get("x"))               # the builder's own geometry never writes them
        self.assertIsNone(geo.get("y"))
        pos = lambda svg: _re.findall(r'<text[^>]* x="([\d.]+)" y="([\d.]+)"', svg)
        self.assertEqual(pos(d.to_svg(mxfile=tree).decode()), [("175", "74")])      # untouched: label_at
        geo.set("x", "0")
        geo.set("y", "0")                              # c4_tree writes these for a midpoint (_t = 0.5)
        self.assertEqual(pos(d.to_svg(mxfile=tree).decode()), pos(drawio_svg.render(tree).decode()))
        self.assertNotEqual(pos(d.to_svg(mxfile=tree).decode()), [("175", "74")])

    def test_native_cylinder_bounded_label_sits_below_the_lid(self) -> None:
        import re as _re
        def base(extra):
            d = drawio.Diagram("c")
            d.vertex("v", ["Store"], (0, 0, 100, 60), style=dict({"shape": "cylinder", "fontSize": "12"}, **extra))
            return float(_re.search(r'<text[^>]* y="([\d.]+)"', d.to_svg().decode()).group(1))
        plain = base({})
        self.assertAlmostEqual(base({"boundedLbl": "1"}) - plain, 9.0, places=1)        # 18 px inset, centre moves 9
        self.assertAlmostEqual(base({"boundedLbl": "1", "size": "0.5"}) - plain, 20.0, places=1)
        self.assertAlmostEqual(base({"boundedLbl": "0"}), plain, places=1)              # numeric zero: no margins
        self.assertAlmostEqual(base({"boundedLbl": "0.0"}), plain, places=1)

    def test_cylinder3_bounded_label_zero_means_off(self) -> None:
        import re as _re
        def base(extra):
            d = drawio.Diagram("c")
            d.vertex("v", ["Store"], (0, 0, 100, 60),
                     style=dict({"shape": "cylinder3", "fontSize": "12", "size": "15"}, **extra))
            return float(_re.search(r'<text[^>]* y="([\d.]+)"', d.to_svg().decode()).group(1))
        plain = base({})
        self.assertAlmostEqual(base({"boundedLbl": "0"}), plain, places=1)
        self.assertNotAlmostEqual(base({"boundedLbl": "1"}), plain, places=1)
