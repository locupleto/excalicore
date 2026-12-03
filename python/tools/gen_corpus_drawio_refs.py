#!/usr/bin/env python3
"""Write ``corpus/drawio/refs/``: draw.io's own SVG export of small, generic diagrams.

Unlike ``cases.json`` (what excalicore wrote, pinned as a change detector), these references come
from draw.io itself. Each ``<name>.drawio`` is a model written here; each ``<name>.ref.svg`` is what
``draw.io -x -f svg`` makes of it. ``tests/test_drawio_refs.py`` renders the model with
``excalicore.drawio_svg`` and compares the two as geometry: same shapes, same positions, same paint.
Text is not compared (draw.io lays it out in a browser); the exports are stored without the
``<switch>`` text fallbacks.

Run on a machine with the draw.io desktop app (``DRAWIO`` overrides its path):

    python3 python/tools/gen_corpus_drawio_refs.py

The tests never need draw.io; only regenerating the references does.
"""

from __future__ import annotations

import os
import plistlib
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "corpus" / "drawio" / "refs"
DRAWIO = os.environ.get("DRAWIO", "/Applications/draw.io.app/Contents/MacOS/draw.io")

_n = [0]


def model(cells: list[str]) -> str:
    return ('<mxfile><diagram id="p" name="p"><mxGraphModel><root><mxCell id="0"/>'
            '<mxCell id="1" parent="0"/>' + "".join(cells) + "</root></mxGraphModel></diagram></mxfile>")


def v(style: str, x, y, w, h, val: str = "", parent: str = "1", id: str | None = None,
      extra: str = "", attrs: str = "", rel: bool = False) -> str:
    _n[0] += 1
    i = id or f"v{_n[0]}"
    return (f'<mxCell id="{i}" value="{val}" style="{style}" vertex="1" parent="{parent}"{attrs}>'
            f'<mxGeometry{" relative=\"1\"" if rel else ""} x="{x}" y="{y}" width="{w}" height="{h}" as="geometry">'
            f'{extra}</mxGeometry></mxCell>')


def e(style: str, src: str | None = None, tgt: str | None = None, pts=(), sp=None, tp=None,
      id: str | None = None) -> str:
    _n[0] += 1
    i = id or f"e{_n[0]}"
    g = ""
    if sp:
        g += f'<mxPoint x="{sp[0]}" y="{sp[1]}" as="sourcePoint"/>'
    if tp:
        g += f'<mxPoint x="{tp[0]}" y="{tp[1]}" as="targetPoint"/>'
    if pts:
        g += '<Array as="points">' + "".join(f'<mxPoint x="{a}" y="{b}"/>' for a, b in pts) + "</Array>"
    s = f' source="{src}"' if src else ""
    t = f' target="{tgt}"' if tgt else ""
    return (f'<mxCell id="{i}" value="" style="{style}" edge="1" parent="1"{s}{t}>'
            f'<mxGeometry relative="1" as="geometry">{g}</mxGeometry></mxCell>')


def grid(items, cols: int, cw: int, ch: int, w: int, h: int, x0: int = 20, y0: int = 20):
    out = []
    for k, st in enumerate(items):
        out.append(v(st, x0 + (k % cols) * cw, y0 + (k // cols) * ch, w, h, ""))
    return out


def cases() -> dict[str, str]:
    c: dict[str, str] = {}

    # --- basic shapes, directions, flips -------------------------------------------------
    tri = []
    for k, d in enumerate(["east", "west", "north", "south"]):
        for j, fl in enumerate(["", "flipH=1;", "flipV=1;", "flipH=1;flipV=1;"]):
            tri.append(f"triangle;direction={d};{fl}fillColor=#dae8fc;strokeColor=#6c8ebf;")
    c["triangles"] = model(grid(tri, 4, 110, 90, 80, 60))

    lanes = []
    for d in ["", "direction=west;", "direction=north;", "direction=south;"]:
        for fl in ["", "flipH=1;", "flipV=1;"]:
            for hz in ["", "horizontal=0;"]:
                lanes.append(f"swimlane;{d}{fl}{hz}startSize=24;fillColor=#fff2cc;"
                             "swimlaneFillColor=#f8cecc;strokeColor=#d6b656;")
    c["swimlanes"] = model(grid(lanes, 6, 150, 130, 130, 110))

    c["rounded-swimlane"] = model([
        v("swimlane;rounded=1;startSize=30;fillColor=#fff2cc;strokeColor=#d6b656;", 20, 20, 200, 120),
        v("swimlane;rounded=1;horizontal=0;startSize=30;fillColor=#fff2cc;strokeColor=#d6b656;", 260, 20, 200, 120),
        v("swimlane;rounded=1;arcSize=40;startSize=40;swimlaneFillColor=#dae8fc;", 20, 180, 200, 120),
    ])

    basics = [
        "rounded=0;fillColor=#dae8fc;strokeColor=#6c8ebf;",
        "rounded=1;fillColor=#dae8fc;strokeColor=#6c8ebf;strokeWidth=3;",
        "rounded=1;arcSize=40;fillColor=#d5e8d4;strokeColor=#82b366;dashed=1;",
        "rounded=1;absoluteArcSize=1;arcSize=24;fillColor=#d5e8d4;strokeColor=#82b366;",
        "ellipse;fillColor=#f8cecc;strokeColor=#b85450;",
        "shape=doubleEllipse;fillColor=#dae8fc;strokeColor=#6c8ebf;",
        "shape=doubleEllipse;fillColor=#dae8fc;strokeColor=#6c8ebf;strokeWidth=3;margin=6;",
        "rhombus;fillColor=#fff2cc;strokeColor=#d6b656;",
        "shape=hexagon;perimeter=hexagonPerimeter2;fillColor=#e1d5e7;strokeColor=#9673a6;",
        "shape=cylinder3;size=15;fillColor=#dae8fc;strokeColor=#6c8ebf;",
        "shape=cylinder3;size=25;direction=south;fillColor=#dae8fc;strokeColor=#6c8ebf;",
        "shape=cylinder3;size=15;direction=west;fillColor=#dae8fc;strokeColor=#6c8ebf;",
        "shape=umlActor;fillColor=#ffffff;strokeColor=#000000;",
        "shape=note;size=20;fillColor=#fff2cc;strokeColor=#d6b656;",
        "shape=line;strokeColor=#333333;strokeWidth=2;",
        "shape=line;strokeColor=#336699;dashed=1;",
        "rounded=0;rotation=30;fillColor=#dae8fc;strokeColor=#6c8ebf;",
        "rhombus;rotation=45;fillColor=#fff2cc;strokeColor=#d6b656;",
        "triangle;rotation=90;fillColor=#fff2cc;strokeColor=#d6b656;",
        "rounded=0;strokeWidth=2;fillColor=#dae8fc;strokeColor=#6c8ebf;",
        "rounded=0;strokeWidth=4;fillColor=#dae8fc;strokeColor=#6c8ebf;dashed=1;dashPattern=8 4;",
        "rounded=0;strokeWidth=3;fillColor=#dae8fc;strokeColor=#6c8ebf;dashed=1;dashPattern=4 4;fixDash=1;",
        "rounded=0;fillColor=none;strokeColor=#6c8ebf;",
        "rounded=0;fillColor=#dae8fc;strokeColor=none;",
    ]
    c["basic-shapes"] = model(grid(basics, 6, 130, 100, 100, 70))

    # --- colour and opacity ----------------------------------------------------------------
    c["colours"] = model(grid([
        "rounded=0;fillColor=rgba(255,0,0,0.3);strokeColor=rgba(0,0,255,0.5);strokeWidth=3;",
        "rounded=0;fillColor=#ff000080;strokeColor=#0000ff40;strokeWidth=3;",
        "rounded=0;fillColor=#abc;strokeColor=#f00;fillOpacity=40;strokeOpacity=60;opacity=80;",
        "rounded=0;fillColor=rgb(10,200,30);strokeColor=#000;",
        "rounded=0;fillColor=red;strokeColor=blue;",
        "shape=mxgraph.archimate3.requirement;fillColor=#abcdef80;fillOpacity=0;strokeOpacity=0;",
        "shape=mxgraph.archimate3.requirement;fillColor=#ffe0b0;strokeColor=#aa5500;fillOpacity=50;strokeOpacity=50;",
        "shape=mxgraph.archimate3.application;appType=comp;archiType=square;fillColor=rgba(255,0,0,0.4);strokeColor=rgba(0,0,0,0.4);",
        "shape=mxgraph.bpmn.shape;perimeter=ellipsePerimeter;symbol=general;outline=standard;fillColor=rgba(255,0,0,0.3);strokeColor=#000080;",
        "shape=mxgraph.bpmn.shape;perimeter=ellipsePerimeter;symbol=message;outline=throwing;fillColor=#ffffff;strokeColor=#000080;opacity=50;",
    ], 5, 130, 100, 100, 70))

    # --- ArchiMate: every type the application stencil carries ------------------------------
    types = ["comp", "collab", "interface", "func", "interaction", "proc", "event", "serv", "passive",
             "goal", "capability", "actor", "node", "equipment", "workPackage", "role", "contract",
             "representation", "product", "deliverable", "plateau", "gap", "driver", "assess", "outcome",
             "principle", "requirement", "constraint", "meaning", "amValue", "grouping", "artifact",
             "sysSw", "location", "facility", "distribution", "material", "resource", "valueStream",
             "course", "device", "path", "netw"]
    arche = {"comp": "square", "collab": "square", "interface": "square", "func": "rounded",
             "interaction": "rounded", "proc": "rounded", "event": "rounded", "serv": "rounded",
             "goal": "oct", "capability": "rounded", "workPackage": "rounded", "driver": "oct",
             "assess": "oct", "outcome": "oct", "principle": "oct", "requirement": "oct",
             "constraint": "oct", "meaning": "oct", "amValue": "oct", "valueStream": "rounded",
             "course": "rounded"}
    cells = []
    for k, t in enumerate(types):
        style = (f"shape=mxgraph.archimate3.application;appType={t};"
                 f"archiType={arche.get(t, 'square')};fillColor=#99ffff;strokeColor=#1b1914;")
        cells.append(v(style, 20 + (k % 7) * 150, 20 + (k // 7) * 100, 130, 80))
    c["archimate"] = model(cells)

    # --- BPMN: events, tasks, gateways, a pool ----------------------------------------------
    ev = []
    for o in ["standard", "eventInt", "eventNonint", "catching", "boundInt", "boundNonint", "throwing", "end"]:
        for s in ["general", "message", "timer", "signal", "error", "terminate"]:
            ev.append(f"shape=mxgraph.bpmn.shape;perimeter=ellipsePerimeter;outline={o};symbol={s};"
                      "strokeColor=#1b1914;fillColor=#ffffff;")
    c["bpmn-events"] = model(grid(ev, 12, 70, 70, 50, 50))
    tk = []
    for m in ["service", "send", "receive", "user", "manual", "businessRule", "script"]:
        tk.append(f"rounded=1;shape=mxgraph.bpmn.task;taskMarker={m};strokeColor=#1b1914;fillColor=#ffffff;")
    for g in ["exclusive", "parallel", "inclusive", "complex", "eventBased"]:
        tk.append(f"shape=mxgraph.bpmn.gateway2;perimeter=rhombusPerimeter;gwType={g};"
                  "strokeColor=#1b1914;fillColor=#ffffff;")
    tk.append("rounded=1;shape=mxgraph.bpmn.task;isLoopStandard=1;strokeColor=#1b1914;fillColor=#ffffff;")
    tk.append("rounded=1;shape=mxgraph.bpmn.task;isLoopMultiParallel=1;taskMarker=user;strokeColor=#1b1914;fillColor=#ffffff;")
    c["bpmn-tasks"] = model(grid(tk, 5, 140, 100, 110, 70))
    c["bpmn-pool"] = model([
        v("shape=swimlane;horizontal=0;startSize=32;container=1;collapsible=0;strokeColor=#1b1914;fillColor=#eae5dd;", 20, 20, 520, 140, "", id="pool"),
        v("shape=mxgraph.bpmn.shape;perimeter=ellipsePerimeter;outline=standard;symbol=general;strokeColor=#1b1914;fillColor=#ffffff;", 70, 70, 36, 36, "", parent="pool", id="st"),
        v("rounded=1;shape=mxgraph.bpmn.task;taskMarker=user;strokeColor=#1b1914;fillColor=#ffffff;", 150, 55, 110, 66, "", parent="pool", id="t1"),
        v("shape=mxgraph.bpmn.gateway2;perimeter=rhombusPerimeter;gwType=exclusive;strokeColor=#1b1914;fillColor=#ffffff;", 310, 68, 40, 40, "", parent="pool", id="gw"),
        v("shape=mxgraph.bpmn.shape;perimeter=ellipsePerimeter;outline=end;symbol=terminate;strokeColor=#1b1914;fillColor=#ffffff;", 420, 70, 36, 36, "", parent="pool", id="en"),
        e("edgeStyle=orthogonalEdgeStyle;html=1;endArrow=block;endFill=1;strokeColor=#1b1914;", "st", "t1"),
        e("edgeStyle=orthogonalEdgeStyle;html=1;endArrow=block;endFill=1;strokeColor=#1b1914;", "t1", "gw"),
        e("edgeStyle=orthogonalEdgeStyle;html=1;endArrow=block;endFill=1;strokeColor=#1b1914;", "gw", "en"),
    ])

    # --- C4 -----------------------------------------------------------------------------------
    c["c4"] = model([
        v("shape=mxgraph.c4.person2;whiteSpace=wrap;html=1;align=center;fillColor=#08427b;strokeColor=#073b6f;fontColor=#ffffff;", 20, 20, 100, 120),
        v("shape=mxgraph.c4.webBrowserContainer2;rounded=0;strokeColor2=#0E7DAD;whiteSpace=wrap;html=1;fillColor=#23a2d9;strokeColor=#0e7dad;fontColor=#ffffff;", 160, 20, 220, 130),
        v("shape=mxgraph.c4.mobileDeviceContainer2;rounded=0;strokeColor2=#0E7DAD;whiteSpace=wrap;html=1;fillColor=#23a2d9;strokeColor=#0e7dad;fontColor=#ffffff;", 420, 20, 90, 130),
        v("shape=mxgraph.c4.mobileDeviceContainer2;rounded=0;strokeColor2=#0E7DAD;whiteSpace=wrap;html=1;fillColor=#23a2d9;strokeColor=#0e7dad;fontColor=#ffffff;", 540, 40, 150, 90),
        v("shape=cylinder3;size=15;whiteSpace=wrap;html=1;boundedLbl=1;fillColor=#23a2d9;strokeColor=#0e7dad;fontColor=#ffffff;", 20, 190, 160, 110),
        v("rounded=1;arcSize=20;dashed=1;fillColor=none;strokeColor=#666666;", 230, 190, 300, 150),
        v("rounded=1;whiteSpace=wrap;html=1;fillColor=#23a2d9;strokeColor=#0e7dad;fontColor=#ffffff;", 260, 220, 120, 80),
    ])

    # --- connectors: routers, waypoints, loops, ports ----------------------------------------
    r = [
        v("rounded=0;fillColor=#dae8fc;", 40, 40, 80, 50, "", id="a1"), v("rounded=0;fillColor=#d5e8d4;", 300, 160, 80, 50, "", id="b1"),
        e("edgeStyle=orthogonalEdgeStyle;html=1;", "a1", "b1"),
        v("rounded=0;fillColor=#dae8fc;", 40, 260, 80, 50, "", id="a2"), v("rounded=0;fillColor=#d5e8d4;", 300, 380, 80, 50, "", id="b2"),
        e("edgeStyle=elbowEdgeStyle;elbow=vertical;html=1;", "a2", "b2"),
        v("rounded=0;fillColor=#dae8fc;", 40, 480, 80, 50, "", id="a3"), v("rounded=0;fillColor=#d5e8d4;", 300, 600, 80, 50, "", id="b3"),
        e("edgeStyle=elbowEdgeStyle;elbow=horizontal;html=1;", "a3", "b3"),
        v("rounded=0;fillColor=#dae8fc;", 40, 700, 80, 50, "", id="a4"), v("rounded=0;fillColor=#d5e8d4;", 300, 820, 80, 50, "", id="b4"),
        e("edgeStyle=entityRelationEdgeStyle;html=1;", "a4", "b4"),
        v("rounded=0;fillColor=#dae8fc;", 480, 40, 80, 50, "", id="a5"), v("rounded=0;fillColor=#d5e8d4;", 720, 160, 80, 50, "", id="b5"),
        e("html=1;", "a5", "b5", pts=[(600, 65), (600, 185)]),
        v("rounded=0;fillColor=#dae8fc;", 480, 260, 80, 50, "", id="a6"), v("rounded=0;fillColor=#d5e8d4;", 720, 380, 80, 50, "", id="b6"),
        e("html=1;rounded=0;", "a6", "b6", pts=[(600, 285), (640, 405)]),
        v("rounded=0;fillColor=#dae8fc;", 480, 480, 80, 50, "", id="a7"), v("rounded=0;fillColor=#d5e8d4;", 720, 600, 80, 50, "", id="b7"),
        e("html=1;curved=1;", "a7", "b7", pts=[(600, 505), (640, 625)]),
        v("rounded=0;fillColor=#dae8fc;", 480, 700, 80, 50, "", id="a8"),
        e("edgeStyle=orthogonalEdgeStyle;html=1;", "a8", "a8", id="loop"),
        v("rounded=0;fillColor=#dae8fc;", 480, 820, 80, 50, "", id="a9"), v("rounded=0;fillColor=#d5e8d4;", 720, 820, 80, 50, "", id="b9"),
        e("html=1;exitX=1;exitY=0.25;exitDx=0;exitDy=0;entryX=0;entryY=0.75;entryDx=0;entryDy=0;", "a9", "b9"),
        e("html=1;endArrow=classic;strokeWidth=3;dashed=1;dashPattern=4 4;fixDash=1;", sp=(840, 40), tp=(900, 240)),
        e("html=1;endArrow=block;startArrow=open;endFill=0;strokeColor=#b85450;strokeOpacity=40;", sp=(860, 300), tp=(960, 340)),
        e("html=1;endArrow=oval;opacity=50;strokeColor=#336699;", sp=(860, 380), tp=(960, 420)),
    ]
    c["routers"] = model(r)

    # an edge that hops over earlier ones
    c["hops"] = model([
        e("html=1;", sp=(20, 100), tp=(300, 100)),
        e("html=1;", sp=(60, 20), tp=(60, 200)),
        e("html=1;jumpStyle=arc;jumpSize=10;", sp=(20, 140), tp=(300, 140)),
        e("html=1;jumpStyle=arc;", sp=(100, 20), tp=(100, 220)),
        e("html=1;jumpStyle=arc;", sp=(140, 20), tp=(140, 220)),
    ])

    # rotation and flips: the terminal-point pipeline, with edgeStyle=none and the others
    c["rotated-terminals"] = model([
        v("rotation=90;rounded=0;fillColor=#dae8fc;", 40, 40, 100, 60, "", id="rs"), v("rounded=0;fillColor=#dae8fc;", 300, 40, 100, 60, "", id="rt"),
        e("edgeStyle=none;html=1;", "rs", "rt"),
        v("rounded=0;flipH=1;fillColor=#dae8fc;", 40, 200, 100, 60, "", id="rs2"), v("rounded=0;fillColor=#dae8fc;", 300, 200, 100, 60, "", id="rt2"),
        e("edgeStyle=none;html=1;exitX=1;exitY=0.25;exitDx=0;exitDy=0;entryX=0;entryY=0.5;", "rs2", "rt2"),
        v("rotation=45;rounded=0;fillColor=#dae8fc;", 40, 360, 100, 60, "", id="rs3"), v("rounded=0;fillColor=#dae8fc;", 300, 380, 100, 60, "", id="rt3"),
        e("edgeStyle=orthogonalEdgeStyle;html=1;", "rs3", "rt3"),
    ])

    # a port (relative child) turned with its rotated parent, and a collapsed container
    c["ports"] = model([
        v("rounded=0;rotation=90;fillColor=#dae8fc;", 100, 60, 200, 100, "", id="par"),
        v("rounded=0;fillColor=#f8cecc;", 1, 0.5, 10, 10, "", parent="par", id="port", rel=True,
          extra='<mxPoint x="-5" y="-5" as="offset"/>'),
        v("rounded=0;fillColor=#d5e8d4;", 400, 100, 60, 40, "", id="tg"),
        e("edgeStyle=none;html=1;", "port", "tg"),
    ])
    c["collapsed"] = model([
        v("swimlane;collapsible=1;startSize=24;fillColor=#fff2cc;", 20, 20, 200, 140, "", id="cc",
          attrs=' collapsed="1"'),
        v("rounded=0;fillColor=#dae8fc;", 40, 50, 80, 60, "", parent="cc", id="ch"),
        v("rounded=0;fillColor=#d5e8d4;", 400, 70, 60, 40, "", id="tg2"),
        e("html=1;edgeStyle=none;", "ch", "tg2"),
    ])

    # --- every marker draw.io registers, at both ends -------------------------------------------
    kinds = ["classic", "classicThin", "block", "blockThin", "open", "openThin", "oval", "diamond",
             "diamondThin", "dash", "box", "cross", "circle", "circlePlus", "halfCircle", "async",
             "openAsync", "baseDash", "doubleBlock", "manyOptional", "ERone", "ERmandOne", "ERmany",
             "ERoneToMany", "ERzeroToOne", "ERzeroToMany", "mermaidExtension", "mermaidDiamond",
             "sysMLFound", "sysMLLost", "sysMLPackCont", "sysMLReqInt", "sysMLProvInt", "sysMLx"]
    m = []
    for i, k in enumerate(kinds):
        y = 30 + i * 40
        for fill in (1, 0):
            x = 20 if fill else 300
            m.append(e(f"endArrow={k};endFill={fill};endSize=10;html=1;rounded=0;", sp=(x, y), tp=(x + 140, y)))
            m.append(e(f"startArrow={k};startFill={fill};startSize=10;endArrow=none;html=1;rounded=0;",
                       sp=(x + 160, y), tp=(x + 280 + (0 if fill else 0), y)))
    c["markers"] = model(m)
    return c


def drawio_version() -> str:
    try:
        plist = Path(DRAWIO).resolve().parents[1] / "Info.plist"
        return plistlib.loads(plist.read_bytes()).get("CFBundleShortVersionString", "unknown")
    except Exception:  # noqa: BLE001
        return "unknown"


def export(src: Path, dst: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out.svg"
        subprocess.run([DRAWIO, "-x", "-f", "svg", "-b", "0", "-o", str(out), str(src)],
                       check=True, capture_output=True, timeout=120)
        svg = out.read_text(encoding="utf-8")
    svg = re.sub(r"<switch>.*?</switch>", "", svg, flags=re.S)       # the text fallbacks
    svg = re.sub(r"<g><g></g></g>|<g></g>", "", svg)
    svg = re.sub(r" content=\"[^\"]*\"", "", svg, count=1)
    dst.write_text(svg, encoding="utf-8")


def main() -> int:
    if not Path(DRAWIO).exists():
        print("draw.io not found; set DRAWIO", file=sys.stderr)
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    for name, xml in cases().items():
        src = OUT / f"{name}.drawio"
        src.write_text(xml, encoding="utf-8")
        export(src, OUT / f"{name}.ref.svg")
        print(name)
    (OUT / "VERSION").write_text(f"draw.io {drawio_version()}\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
