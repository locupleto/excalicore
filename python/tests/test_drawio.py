"""The draw.io builder: containment, attachment, and the two files.

Structural checks only; whether draw.io itself accepts the output was checked
by exporting through the draw.io desktop CLI (``drawio -x -f png``), which
renders the ``.drawio`` and the ``.drawio.svg`` identically.
"""

from __future__ import annotations

import json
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
