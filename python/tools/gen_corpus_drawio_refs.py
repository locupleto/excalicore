#!/usr/bin/env python3
"""Write ``corpus/drawio/refs/``: draw.io's own SVG export of small, generic diagrams.

Unlike ``cases.json`` (what excalicore wrote, pinned as a change detector), these references come
from draw.io itself. Each ``<name>.drawio`` is a model written here; each ``<name>.ref.svg`` is what
``draw.io -x -f svg`` makes of it. ``tests/test_drawio_refs.py`` renders the model with
``excalicore.drawio_svg`` and compares the two as geometry: same shapes, same positions, same paint.
Plain-text labels are compared too (string, anchor, size, weight, family, decoration, colour,
position within 2.5 px); labels draw.io lays out in a browser are not. The exports are stored without
the ``<switch>`` text fallbacks.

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
      id: str | None = None, rel: bool = True, gx=None, gy=None, off=None) -> str:
    """An edge. rel=False leaves ``relative`` out of its geometry (draw.io then centres the label on the
    middle of its ends); gx and gy are the label's place along and across the line, off its offset."""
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
    if off:
        g += f'<mxPoint x="{off[0]}" y="{off[1]}" as="offset"/>'
    pos = "".join(f' {k}="{val}"' for k, val in (("x", gx), ("y", gy)) if val is not None)
    return (f'<mxCell id="{i}" value="" style="{style}" edge="1" parent="1"{s}{t}>'
            f'<mxGeometry{" relative=\"1\"" if rel else ""}{pos} as="geometry">{g}</mxGeometry></mxCell>')


def grid(items, cols: int, cw: int, ch: int, w: int, h: int, x0: int = 20, y0: int = 20):
    out = []
    for k, st in enumerate(items):
        out.append(v(st, x0 + (k % cols) * cw, y0 + (k // cols) * ch, w, h, ""))
    return out


_AM_TYPES = ["comp", "collab", "interface", "func", "interaction", "proc", "event", "serv", "passive",
         "goal", "capability", "actor", "node", "equipment", "workPackage", "role", "contract",
         "representation", "product", "deliverable", "plateau", "gap", "driver", "assess", "outcome",
         "principle", "requirement", "constraint", "meaning", "amValue", "grouping", "artifact",
         "sysSw", "location", "facility", "distribution", "material", "resource", "valueStream",
         "course", "device", "path", "netw"]
_AM_ARCHE = {"comp": "square", "collab": "square", "interface": "square", "func": "rounded",
         "interaction": "rounded", "proc": "rounded", "event": "rounded", "serv": "rounded",
         "goal": "oct", "capability": "rounded", "workPackage": "rounded", "driver": "oct",
         "assess": "oct", "outcome": "oct", "principle": "oct", "requirement": "oct",
         "constraint": "oct", "meaning": "oct", "amValue": "oct", "valueStream": "rounded",
         "course": "rounded"}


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
    types, arche = _AM_TYPES, _AM_ARCHE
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
        v("shape=mxgraph.c4.mobileDeviceContainer;rounded=0;strokeColor2=#0E7DAD;whiteSpace=wrap;html=1;fillColor=#23a2d9;strokeColor=#0e7dad;fontColor=#ffffff;", 420, 20, 90, 130),
        v("shape=mxgraph.c4.mobileDeviceContainer;rounded=0;strokeColor2=#0E7DAD;whiteSpace=wrap;html=1;fillColor=#23a2d9;strokeColor=#0e7dad;fontColor=#ffffff;", 540, 40, 150, 90),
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


    # --- the C4 frames with every paint property ---------------------------------------------------
    c4p = []
    k = 0
    for st in [
        "strokeColor2=#0E7DAD;fillColor=#23a2d9;strokeColor=#118acd;",
        "fillOpacity=0;strokeOpacity=0;strokeWidth=5;dashed=1;fillColor=#23a2d9;strokeColor=#118acd;",
        "fillColor=rgba(35,162,217,0.5);strokeColor=rgba(1,2,3,0.4);strokeColor2=#ff000080;",
        "fillOpacity=50;strokeOpacity=30;opacity=80;fillColor=#23a2d9;strokeColor=#118acd;strokeWidth=3;",
        "",
    ]:
        c4p.append(v("shape=mxgraph.c4.webBrowserContainer2;" + st, 20 + k * 220, 20, 200, 120))
        c4p.append(v("shape=mxgraph.c4.webBrowserContainer;" + st, 20 + k * 220, 170, 200, 120))
        c4p.append(v("shape=mxgraph.c4.mobileDeviceContainer;" + st, 20 + k * 220, 320, 80, 140))
        c4p.append(v("shape=mxgraph.c4.mobileDeviceContainer;" + st, 120 + k * 220, 320, 100, 70))
        k += 1
    c4p.append(v("shape=mxgraph.c4.webBrowserContainer2;", 20, 500, 50, 30))
    c4p.append(v("shape=mxgraph.c4.mobileDeviceContainer;", 100, 500, 44, 30))
    c4p.append(v("shape=mxgraph.c4.mobileDeviceContainer2;fillColor=#23a2d9;strokeColor=#118acd;", 180, 500, 80, 140))
    c["c4-paints"] = model(c4p)

    # --- perimeters: triangle (every direction), hexagon, hexagon2, with several routers -------------
    per = []
    n = 0
    for shape in ["triangle;direction=east;", "triangle;direction=west;", "triangle;direction=north;",
                  "triangle;direction=south;", "triangle;", "shape=triangle;perimeter=trianglePerimeter;flipH=1;",
                  "shape=hexagon;perimeter=hexagonPerimeter;", "shape=hexagon;perimeter=hexagonPerimeter;direction=north;",
                  "shape=hexagon;perimeter=hexagonPerimeter2;size=0.3;",
                  "shape=hexagon;perimeter=hexagonPerimeter2;fixedSize=1;size=30;",
                  "shape=hexagon;perimeter=hexagonPerimeter2;direction=north;size=0.2;"]:
        for router in ["edgeStyle=none;", "edgeStyle=orthogonalEdgeStyle;", "edgeStyle=elbowEdgeStyle;elbow=vertical;"]:
            x0, y0 = 20 + (n % 6) * 330, 20 + (n // 6) * 190
            sid, tid = f"ps{n}", f"pt{n}"
            per.append(v(shape + "fillColor=#dae8fc;", x0, y0, 100, 60, id=sid))
            per.append(v("rounded=0;fillColor=#d5e8d4;", x0 + 200 + (n % 3) * 7, y0 + 70 + (n % 4) * 5, 90, 50, id=tid))
            per.append(e(router + "html=1;", sid, tid, id=f"pe{n}"))
            per.append(v("rounded=0;fillColor=#f8cecc;", x0 + 120, y0 + 100, 60, 40, id=f"pu{n}"))
            per.append(e(router + "html=1;endArrow=none;", f"pu{n}", sid, id=f"pf{n}"))
            n += 1
    c["perimeters"] = model(per)

    # --- sourcePort / targetPort ---------------------------------------------------------------------
    c["port-terminals"] = model([
        v("rounded=0;fillColor=#dae8fc;", 40, 40, 200, 100, "", id="pp"),
        v("rounded=0;fillColor=#f8cecc;", 1, 0.25, 10, 10, "", parent="pp", id="pq", rel=True,
          extra='<mxPoint x="-5" y="-5" as="offset"/>'),
        v("rounded=0;fillColor=#d5e8d4;", 340, 40, 100, 60, "", id="pr"),
        e("edgeStyle=none;html=1;sourcePort=pq;", "pp", "pr"),
        v("rounded=0;fillColor=#dae8fc;", 40, 240, 200, 100, "", id="pp2"),
        v("rounded=0;fillColor=#f8cecc;", 0.5, 1, 10, 10, "", parent="pp2", id="pq2", rel=True,
          extra='<mxPoint x="-5" y="-5" as="offset"/>'),
        v("rounded=0;fillColor=#d5e8d4;", 340, 300, 100, 60, "", id="pr2"),
        e("edgeStyle=orthogonalEdgeStyle;html=1;sourcePort=pq2;targetPort=nothere;", "pp2", "pr2"),
        v("rounded=0;fillColor=#d5e8d4;", 40, 440, 100, 60, "", id="pr3"),
        v("rounded=0;fillColor=#dae8fc;", 340, 440, 200, 100, "", id="pp3"),
        v("rounded=0;fillColor=#f8cecc;", 0, 0.5, 10, 10, "", parent="pp3", id="pq3", rel=True,
          extra='<mxPoint x="-5" y="-5" as="offset"/>'),
        e("html=1;targetPort=pq3;", "pr3", "pp3"),
    ])

    # --- hidden terminals ------------------------------------------------------------------------------
    c["hidden"] = model([
        v("rounded=0;fillColor=#dae8fc;", 40, 40, 100, 60, "", id="hp"),
        v("rounded=0;fillColor=#f8cecc;", 10, 10, 30, 40, "", parent="hp", id="hc", attrs=' visible="0"'),
        v("rounded=0;fillColor=#d5e8d4;", 300, 40, 100, 60, "", id="ht"),
        e("edgeStyle=none;html=1;", "hc", "ht"),
        v("swimlane;fillColor=#fff2cc;container=1;", 40, 200, 160, 120, "", id="hs"),
        v("swimlane;fillColor=#e1d5e7;container=1;", 10, 30, 120, 80, "", parent="hs", id="hs2", attrs=' visible="0"'),
        v("rounded=0;fillColor=#f8cecc;", 10, 30, 40, 30, "", parent="hs2", id="hs3"),
        v("rounded=0;fillColor=#d5e8d4;", 300, 230, 100, 60, "", id="ht2"),
        e("edgeStyle=none;html=1;", "hs3", "ht2"),
    ])

    # --- arrowhead fill and stroke opacity ---------------------------------------------------------------
    mo = []
    for i, st in enumerate(["fillOpacity=50;", "fillOpacity=0;", "fillOpacity=50;strokeOpacity=30;opacity=80;strokeColor=#ff000080;",
                            "endFill=0;fillOpacity=50;fillColor=#00ff0080;", "endArrow=block;fillOpacity=20;strokeColor=rgba(0,0,255,0.5);",
                            "endArrow=sysMLProvInt;endSize=40;"]):
        mo.append(e("html=1;endArrow=classic;" + st, sp=(20, 30 + i * 50), tp=(160, 30 + i * 50)))
    c["marker-opacity"] = model(mo)

    # --- alpha in swimlane bodies, text and fonts --------------------------------------------------------
    c["alpha-text"] = model([
        v("swimlane;startSize=24;fillColor=#0000ff;fillOpacity=50;swimlaneFillColor=#ff0000;", 20, 20, 100, 80),
        v("swimlane;startSize=24;fillColor=rgba(0,0,255,0.2);swimlaneFillColor=rgba(255,0,0,0.4);", 140, 20, 100, 80),
        v("swimlane;startSize=24;fillColor=#0000ff;swimlaneFillColor=#ff0000;opacity=50;", 260, 20, 100, 80),
        v("swimlane;startSize=24;fillColor=rgba(0,0,255,0.2);swimlaneFillColor=#ff0000;", 380, 20, 100, 80),
        v("rounded=0;html=0;fontColor=#ff000040;", 20, 140, 100, 40, "Hello"),
        v("rounded=0;html=0;fontColor=rgba(0,128,0,0.5);", 140, 140, 100, 40, "World"),
        v("rounded=0;html=0;fontColor=#336699;", 260, 140, 100, 40, "Plain"),
    ])

    # --- rounded triangles, swimlane absoluteArcSize -----------------------------------------------------
    c["rounded-polygons"] = model([
        v("swimlane;rounded=1;startSize=40;absoluteArcSize=1;arcSize=4;", 20, 20, 100, 80),
        v("swimlane;rounded=1;startSize=40;absoluteArcSize=1;arcSize=30;", 140, 20, 100, 80),
        v("swimlane;rounded=1;startSize=30;", 260, 20, 100, 80),
        v("swimlane;rounded=1;startSize=30;horizontal=0;absoluteArcSize=1;arcSize=20;", 380, 20, 100, 80),
        v("triangle;rounded=1;", 20, 140, 80, 60),
        v("triangle;rounded=1;arcSize=40;direction=north;", 140, 140, 80, 60),
        v("triangle;rounded=1;arcSize=10;absoluteArcSize=1;", 260, 140, 80, 60),
        v("triangle;rounded=1;direction=west;flipV=1;", 380, 140, 80, 60),
    ])

    # --- labels: plain text, so draw.io exports <text> elements ------------------------------------------
    lb = []
    k = 0
    for st, val in [
        ("", "Plain"),
        ("align=left;spacingLeft=10;", "Left"),
        ("align=right;spacingRight=10;", "Right"),
        ("verticalAlign=top;spacingTop=4;", "Top"),
        ("verticalAlign=bottom;spacingBottom=4;", "Bottom"),
        ("labelPosition=right;align=left;", "Outside"),
        ("verticalLabelPosition=bottom;verticalAlign=top;", "Below"),
        ("fontSize=20;fontStyle=1;", "Big"),
        ("fontColor=#ff000080;", "Alpha"),
        ("rotation=90;", "Turned"),
        ("swimlane;startSize=24;", "Lane"),
        ("swimlane;startSize=24;horizontal=0;", "Side"),
        ("swimlane;startSize=24;direction=west;", "West"),
        ("triangle;", "Tri"),
        ("shape=doubleEllipse;", "Ring"),
        ("rhombus;", "Dia"),
        ("shape=cylinder3;size=15;", "Can"),
        ("rounded=0;labelBorderColor=none;", "One&#xa;Two"),
        ("shape=cylinder3;size=15;boundedLbl=1;", "Bound"),
        ("shape=cylinder3;size=20;boundedLbl=1;direction=south;", "South"),
        ("shape=cylinder3;size=20;boundedLbl=1;direction=west;", "West2"),
        ("shape=mxgraph.c4.person2;", "Per2"),
        ("shape=mxgraph.c4.person;", "Per1"),
        ("shape=mxgraph.c4.mobileDeviceContainer;boundedLbl=1;", "Mob"),
        ("shape=mxgraph.c4.mobileDeviceContainer;", "Mob2"),
    ]:
        k += 1
        x0, y0 = 20 + (k % 6) * 170, 20 + (k // 6) * 120
        lb.append(v("html=0;" + st, x0, y0, 120, 70, val))
    lb.append(v("html=0;rounded=0;", 20, 640, 120, 60, "Offset", extra='<mxPoint x="20" y="15" as="offset"/>'))
    lb.append(v("rounded=0;fillColor=#dae8fc;", 200, 640, 100, 60, "", id="la"))
    lb.append(v("rounded=0;fillColor=#d5e8d4;", 420, 640, 100, 60, "", id="lc"))
    lb.append(e("html=0;", "la", "lc", id="le").replace('value=""', 'value="Edge"'))
    c["labels"] = model(lb)

    # --- edge labels: alignment, spacing, fonts, paint -----------------------------------------------------
    el = []
    for k, st in enumerate(["", "align=left;", "align=right;", "verticalAlign=top;", "verticalAlign=bottom;",
                            "align=left;spacingLeft=12;", "align=right;spacingRight=12;", "verticalAlign=top;spacingTop=6;",
                            "verticalAlign=bottom;spacingBottom=6;", "spacing=8;align=left;", "fontStyle=3;fontSize=14;",
                            "labelBackgroundColor=#ff000080;", "labelBackgroundColor=#ffff00;labelBorderColor=rgba(0,0,255,0.5);",
                            "fontFamily=Courier New;fontColor=#336699;", "align=left;verticalAlign=top;spacing=6;"]):
        y = 40 + k * 60
        el.append(e("html=1;endArrow=none;" + st, sp=(40, y), tp=(260, y), id=f"el{k}").replace('value=""', 'value="Edge label %d"' % k))
        el[-1] = el[-1].replace("html=1;", "html=0;")
    c["edge-labels"] = model(el)

    # --- overall opacity and opacityGroup ------------------------------------------------------------------
    op = []
    for k, st in enumerate(["rounded=0;", "ellipse;", "rhombus;", "triangle;", "swimlane;startSize=24;swimlaneFillColor=#ffffcc;",
                            "shape=hexagon;size=0.25;", "shape=cylinder3;size=15;", "shape=mxgraph.c4.person2;",
                            "shape=mxgraph.c4.webBrowserContainer2;", "shape=mxgraph.c4.mobileDeviceContainer;",
                            "shape=doubleEllipse;", "shape=note;", "shape=umlActor;", "shape=mxgraph.archimate3.application;appType=comp;"]):
        for j, extra in enumerate(["opacity=50;", "opacity=50;opacityGroup=1;", "opacity=50;fillOpacity=50;strokeOpacity=80;"]):
            x, y = 20 + j * 150, 20 + k * 100
            op.append(v("fillColor=#0000ff;strokeColor=#ff0000;strokeWidth=3;" + st + extra, x, y, 100, 60))
            op.append(v("rounded=0;fillColor=#00cc00;strokeColor=none;", x + 60, y + 20, 70, 30))
    c["opacity"] = model(op)

    # --- hexagons: size and fixedSize, and a connector to each ---------------------------------------------
    hx = []
    for k, st in enumerate(["shape=hexagon;", "shape=hexagon;fixedSize=1;", "shape=hexagon;size=0.75;", "shape=hexagon;size=2;",
                            "shape=hexagon;fixedSize=1;size=30;", "shape=hexagon;fixedSize=1;size=80;",
                            "shape=hexagon;fixedSize=1;perimeter=hexagonPerimeter2;", "shape=hexagon;perimeter=hexagonPerimeter2;size=0.4;",
                            "shape=hexagon;fixedSize=1;rounded=1;arcSize=30;"]):
        x, y = 20, 20 + k * 110
        hx.append(v(st, x, y, 100, 60, id=f"hx{k}"))
        hx.append(v("rounded=0;fillColor=#d5e8d4;", x + 220, y - 30 + (k % 3) * 40, 60, 40, id=f"ht{k}"))
        hx.append(e("edgeStyle=none;html=1;endArrow=none;", f"hx{k}", f"ht{k}"))
    c["hexagons"] = model(hx)

    # --- the legacy mxgraph.bpmn.shape: every background, outline and symbol it registers -----------------------
    bs = []
    k = 0
    outlines = ["none", "standard", "eventInt", "eventNonint", "catching", "boundInt", "boundNonint", "throwing", "end"]
    symbols = ["general", "message", "timer", "escalation", "conditional", "link", "error", "cancel", "compensation",
               "signal", "multiple", "parallelMultiple", "terminate", "exclusiveGw", "parallelGw", "complexGw", "star"]
    for bg in ("none", "gateway"):
        for o in outlines:
            bs.append(v(f"shape=mxgraph.bpmn.shape;background={bg};outline={o};symbol=message;fillColor=#dae8fc;strokeColor=#6c8ebf;",
                        20 + (k % 9) * 90, 20 + (k // 9) * 90, 70, 70)); k += 1
        for sy in symbols:
            for o in ("standard", "throwing"):
                bs.append(v(f"shape=mxgraph.bpmn.shape;background={bg};outline={o};symbol={sy};fillColor=#d5e8d4;strokeColor=#82b366;",
                            20 + (k % 9) * 90, 20 + (k // 9) * 90, 70, 70)); k += 1
    bs.append(v("shape=mxgraph.bpmn.shape;background=gateway;outline=none;symbol=general;", 20 + (k % 9) * 90, 20 + (k // 9) * 90, 100, 60))
    c["bpmn-shape"] = model(bs)

    # --- opacityGroup across painters and connectors ---------------------------------------------------------
    og = []
    k = 0
    for st in ["shape=mxgraph.bpmn.task2;taskMarker=user;", "shape=mxgraph.bpmn.event;outline=throwing;symbol=message;",
               "shape=mxgraph.bpmn.shape;outline=end;symbol=signal;", "shape=mxgraph.bpmn.gateway2;gwType=exclusive;",
               "shape=mxgraph.bpmn.data2;", "shape=mxgraph.bpmn.task;taskMarker=service;", "shape=datastore;",
               "shape=mxgraph.archimate3.application;appType=comp;"]:
        for extra in ("opacity=50;", "opacity=50;opacityGroup=1;"):
            x, y = 20 + (k % 4) * 180, 20 + (k // 4) * 110
            og.append(v("fillColor=#0000ff;strokeColor=#ff0000;strokeWidth=3;" + st + extra, x, y, 100, 70))
            og.append(v("rounded=0;fillColor=#00cc00;strokeColor=none;", x + 60, y + 25, 70, 30))
            k += 1
    for extra in ("opacity=50;", "opacity=50;opacityGroup=1;", "opacity=50;opacityGroup=1;endArrow=block;startArrow=open;"):
        y = 20 + (k // 4 + 1) * 110 + (len(og) % 7) * 0
        og.append(e("strokeWidth=6;strokeColor=#ff0000;endArrow=classic;endSize=12;" + extra, sp=(20, y), tp=(220, y)))
        og.append(e("strokeWidth=6;strokeColor=#0000ff;endArrow=classic;endSize=12;" + extra, sp=(120, y - 40), tp=(120, y + 40)))
        k += 4
    c["opacity-group"] = model(og)

    # --- html=0 with whiteSpace=wrap: draw.io wraps it (its Graph treats whiteSpace=wrap as a reason for a
    # browser-laid-out label), the export keeps the label in a foreignObject ---------------------------------
    c["wrap-plain"] = model([v("html=0;whiteSpace=wrap;rounded=0;", 20, 20, 100, 60, "Alpha Bravo Charlie")])

    # --- draw.io's named styles: what a bare `text;`, `label;`, `line;` ... adds ----------------------------
    c["named-styles"] = model([
        v("text;html=0;", 20, 20, 120, 40, "Text style"),
        v("label;html=0;", 160, 20, 160, 50, "Label style"),
        v("line;html=0;", 340, 20, 120, 40, "Line style"),
        v("group;html=0;", 480, 20, 120, 40, "Group style"),
        v("swimlane;html=0;", 20, 100, 160, 80, "Swimlane style"),
        v("text;html=0;align=center;verticalAlign=middle;strokeColor=#000000;", 200, 100, 120, 40, "Override"),
        v("label;html=0;rounded=0;fillColor=#dae8fc;", 340, 100, 160, 50, "Plain label"),
    ])

    # --- captions outside a shape: the shape's own label bounds are for centred labels only -------------------
    cap = []
    for k, st in enumerate(["", "shape=cylinder3;boundedLbl=1;size=15;", "shape=mxgraph.c4.person2;", "shape=mxgraph.c4.person;",
                            "swimlane;startSize=24;", "shape=mxgraph.c4.mobileDeviceContainer;boundedLbl=1;",
                            "shape=doubleEllipse;", "swimlane;startSize=24;horizontal=0;"]):
        for j, pos in enumerate(["verticalLabelPosition=bottom;verticalAlign=top;", "labelPosition=right;align=left;",
                                 "labelPosition=left;align=right;", ""]):
            if "horizontal=0" in st and "verticalLabelPosition" in pos:
                continue      # a turned header's label below the box: not modelled
            cap.append(v("html=0;rounded=0;" + st + pos, 20 + j * 260, 20 + k * 130, 100, 60, "Caption"))
    c["captions"] = model(cap)

    # --- overflow=hidden: where draw.io clips ------------------------------------------------------------
    ovf = []
    for k, (st, w, h) in enumerate([("", 100, 30), ("spacing=10;", 100, 40), ("spacingLeft=10;align=left;", 100, 30),
                                    ("verticalAlign=top;spacingTop=6;spacing=0;", 100, 30), ("align=right;spacingRight=8;", 100, 30),
                                    ("verticalAlign=bottom;spacingBottom=6;", 100, 30), ("labelPosition=right;align=left;", 60, 30),
                                    ("swimlane;startSize=20;", 100, 60), ("rotation=90;", 100, 30), ("labelWidth=40;", 100, 30),
                                    ("verticalLabelPosition=bottom;verticalAlign=top;", 100, 30), ("overflow=visible;", 100, 30),
                                    ("labelPosition=right;align=right;spacing=10;", 100, 40),
                                    ("verticalLabelPosition=bottom;verticalAlign=top;spacing=8;spacingTop=3;", 100, 30),
                                    ("labelPosition=left;align=left;spacingLeft=6;spacingRight=4;", 80, 30),
                                    ("labelWidth=40;spacing=6;", 100, 30), ("labelPosition=right;align=left;spacingLeft=8;", 60, 30),
                                    ("verticalLabelPosition=top;verticalAlign=bottom;spacingBottom=5;", 100, 30),
                                    ("shape=cylinder3;boundedLbl=1;size=15;spacing=6;", 100, 60),
                                    ("shape=mxgraph.c4.person2;spacingTop=4;", 100, 60)]):
        st = st if "overflow" in st else "overflow=hidden;" + st
        ovf.append(v("html=0;rounded=0;" + st, 20 + (k % 4) * 300, 20 + (k // 4) * 160, w, h,
                     "one&#xa;two&#xa;three&#xa;four&#xa;a long long long label here"))
    c["overflow"] = model(ovf)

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
    # a non-default strokeWidth and a coloured strokeColor: draw.io sets some icon widths itself
    # (setStrokeWidth(n)) and the stand-alone symbols take their ink from strokeColor
    types, arche = _AM_TYPES, _AM_ARCHE
    wide = []
    for k, t in enumerate(types):
        style = (f"shape=mxgraph.archimate3.application;appType={t};"
                 f"archiType={arche.get(t, 'square')};fillColor=#99ffff;strokeColor=#aa0000;strokeWidth=3;")
        wide.append(v(style, 20 + (k % 7) * 150, 20 + (k // 7) * 100, 130, 80))
    c["archimate-widths"] = model(wide)
    solo = ["actor", "artifact", "assess", "capability", "collaboration", "commNetw", "component",
            "constraint", "contractSmall", "course", "deliverable", "device", "distribution", "driver",
            "equipment", "event", "event2", "facility", "function", "gapIcon", "goal", "grouping",
            "interaction", "interface", "locationIcon", "material", "network", "node", "outcome",
            "passive", "path", "plateau", "principle", "process", "productSmall", "representation",
            "representationSmall", "requirement", "resource", "role", "service", "sysSw", "valueStream",
            "workPackage", "businessObject", "contract", "product", "location", "gap"]
    solos = [v(f"shape=mxgraph.archimate3.{t};fillColor=#99ffff;strokeColor=#cc0000;strokeWidth=3;",
               20 + (k % 7) * 150, 20 + (k // 7) * 110, 130, 90) for k, t in enumerate(solo)]
    for k, t in enumerate(["sysSw", "device", "facility", "equipment", "plateau"]):
        solos.append(v(f"shape=mxgraph.archimate3.tech;techType={t};fillColor=#99ffff;strokeColor=#cc0000;strokeWidth=3;",
                       20 + ((len(solo) + k) % 7) * 150, 20 + ((len(solo) + k) // 7) * 110, 130, 90))
    c["archimate-standalone"] = model(solos)
    inks = []
    for t in ["goal", "driver", "plateau", "principle", "network", "course", "workPackage"]:
        for extra in ["strokeColor=#ff0000;", "strokeColor=none;", "strokeColor=#ff000080;",
                      "strokeColor=#ff0000;strokeOpacity=50;fillOpacity=50;", "strokeColor=#ff0000;opacity=50;"]:
            inks.append(f"shape=mxgraph.archimate3.{t};fillColor=#99ffff;{extra}")
    c["archimate-ink"] = model(grid(inks, 5, 150, 110, 130, 90))

    # a box joined to itself: no control point or one, on every terminal shape (rotated too), under
    # an orthogonal and under the default edge style
    loops = []
    k = 0
    for vs in ["rounded=0;", "ellipse;", "rhombus;", "rounded=0;rotation=30;"]:
        for es in ["edgeStyle=orthogonalEdgeStyle;html=1;", "html=1;"]:
            for where in ("none", "right", "above"):
                x, y = 40 + (k % 4) * 300, 40 + (k // 4) * 220
                k += 1
                cid = f"lp{k}"
                loops.append(v(f"{vs}fillColor=#dae8fc;", x, y, 100, 60, "", id=cid))
                cp = {"none": [], "right": [(x + 160, y + 40)], "above": [(x + 80, y - 72)]}[where]
                loops.append(e(es, cid, cid, pts=cp))
    c["loops"] = model(loops)

    # a rounded rhombus: addPoints with arcSize / 2
    c["rhombus-rounded"] = model(grid([
        "rhombus;rounded=1;", "rhombus;rounded=1;arcSize=50;", "rhombus;rounded=1;arcSize=0;",
        "rhombus;rounded=0;arcSize=50;", "rhombus;rounded=1;arcSize=100;strokeWidth=3;fillColor=#dae8fc;",
    ], 3, 160, 110, 100, 60))

    # an edge label's wrapping width: labelWidth, else the geometry's width, else none (2 px)
    ew = []
    for k, (st, gw) in enumerate([("labelWidth=120;", None), ("", 60), ("labelWidth=80;", 200),
                                  ("", None), ("labelWidth=0;", 90), ("labelWidth=150;spacing=10;", None)]):
        y = 40 + k * 60
        cell = e("html=0;whiteSpace=wrap;endArrow=none;" + st, sp=(40, y), tp=(340, y), id=f"ew{k}")
        cell = cell.replace('value=""', 'value="Sends data to service"')
        if gw is not None:
            cell = cell.replace('<mxGeometry relative="1"', f'<mxGeometry relative="1" width="{gw}"')
        ew.append(cell)
    c["edge-label-wrap"] = model(ew)

    # the native cylinder (mxCylinder), not cylinder3
    c["cylinder-native"] = model(grid([
        "shape=cylinder;fillColor=#dae8fc;", "shape=cylinder;fillColor=none;", "shape=cylinder;strokeWidth=3;fillColor=#dae8fc;",
        "shape=cylinder;fillColor=#dae8fc;dashed=1;", "shape=cylinder3;fillColor=#dae8fc;",
    ], 3, 160, 130, 100, 60) + [v("shape=cylinder;fillColor=#dae8fc;", 20, 300, 60, 220),
                               v("shape=cylinder;fillColor=#dae8fc;", 120, 300, 140, 30)])

    # label places on bent edges, among them exactly at a bend (draw.io takes the segment after it) and
    # with a perpendicular offset; and the non-relative geometry, whose label is centred on the middle of
    # the two ends (not of the route's bounds) plus the offset
    lb = []
    for k, (gx, gy, off) in enumerate([(0, 20, None), (0, -20, None), (0, 0, None), (-0.5, 20, None), (0.5, -20, None),
                                       (0, 20, (10, 5)), (-1, 15, None), (1, 15, None), (0.25, 0, (0, -12))]):
        x0, y0 = 40 + (k % 3) * 260, 40 + (k // 3) * 200
        lb.append(e("html=0;endArrow=none;", sp=(x0, y0), tp=(x0 + 100, y0 + 100), pts=[(x0 + 100, y0)],
                    id=f"bl{k}", gx=gx, gy=gy, off=off).replace('value=""', f'value="L{k}"'))
    lb.insert(0, v("rounded=0;fillColor=none;", 0, 0, 10, 10, ""))    # the corner the two exports are anchored by
    c["edge-label-bends"] = model(lb)
    nr = []
    for k, off in enumerate([None, (0, -14), (12, 8)]):
        x0, y0 = 40 + k * 260, 40
        nr.append(e("html=0;endArrow=none;", sp=(x0, y0), tp=(x0, y0 + 160), pts=[(x0 + 200, y0), (x0 + 200, y0 + 160)],
                    id=f"nr{k}", rel=False, off=off).replace('value=""', f'value="N{k}"'))
    nr.insert(0, v("rounded=0;fillColor=none;", 0, 0, 10, 10, ""))
    c["edge-label-nonrelative"] = model(nr)

    # an end that names a hidden terminal clears the edge even when the file gives the end a point; an
    # end that names nothing keeps its point
    c["hidden-with-points"] = model([
        v("rounded=0;fillColor=#dae8fc;", 20, 20, 100, 60, "", id="hh1", attrs=' visible="0"'),
        v("rounded=0;fillColor=#d5e8d4;", 220, 20, 100, 60, "", id="hv1"),
        e("html=0;", "hh1", "hv1", sp=(120, 50), tp=(220, 50), id="he1").replace('value=""', 'value="gone"'),
        v("rounded=0;fillColor=#d5e8d4;", 220, 140, 100, 60, "", id="hv2"),
        e("html=0;", None, "hv2", sp=(20, 170), tp=(220, 170), id="he2").replace('value=""', 'value="kept"'),
        v("rounded=0;fillColor=#dae8fc;", 20, 260, 100, 60, "", id="hh3", attrs=' visible="0"'),
        v("rounded=0;fillColor=#d5e8d4;", 220, 260, 100, 60, "", id="hv3"),
        e("html=1;", "hv3", "hh3", sp=(220, 290), tp=(120, 290), id="he3"),
    ])

    # the native cylinder's size is a fraction of the height; a swimlane's divider can be switched off
    c["cylinder-size"] = model(grid([
        "shape=cylinder;size=0.15;fillColor=#dae8fc;", "shape=cylinder;size=0.5;fillColor=#dae8fc;",
        "shape=cylinder;size=0;fillColor=#dae8fc;", "shape=cylinder;size=2;fillColor=#dae8fc;",
        "shape=cylinder;size=-1;fillColor=#dae8fc;",
    ], 3, 160, 130, 100, 60))
    c["swimlane-line"] = model(grid([
        "swimlane;startSize=24;swimlaneLine=0;fillColor=#dae8fc;", "swimlane;startSize=24;swimlaneLine=1;fillColor=#dae8fc;",
        "swimlane;startSize=24;swimlaneLine=0;rounded=1;fillColor=#dae8fc;swimlaneFillColor=#ffffff;",
        "swimlane;startSize=24;horizontal=0;swimlaneLine=0;fillColor=#dae8fc;",
        "swimlane;startSize=0;fixedHeader=1;fillColor=#dae8fc;",
    ], 3, 240, 150, 200, 100))

    # a native cylinder's bounded label sits below the lid (mxCylinder.getLabelMargins)
    cl = []
    for k, st in enumerate(["shape=cylinder;boundedLbl=1;", "shape=cylinder;boundedLbl=1;size=0.5;", "shape=cylinder;boundedLbl=1;size=0.05;",
                            "shape=cylinder;", "shape=cylinder;boundedLbl=1;direction=south;", "shape=cylinder;boundedLbl=1;direction=west;"]):
        cl.append(v("html=0;fillColor=#dae8fc;" + st, 20 + (k % 3) * 160, 20 + (k // 3) * 150, 100, 100 if "south" in st or "west" in st else 60, "Store"))
    c["cylinder-label"] = model(cl)

    return c


def drawio_version() -> str:
    try:
        plist = Path(DRAWIO).resolve().parents[1] / "Info.plist"
        return plistlib.loads(plist.read_bytes()).get("CFBundleShortVersionString", "unknown")
    except Exception:  # noqa: BLE001
        return "unknown"


RAW = ("wrap-plain", "edge-label-wrap")       # exports kept with their <switch> (draw.io lays these labels out in a browser)


def export(src: Path, dst: Path, raw: bool = False) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out.svg"
        subprocess.run([DRAWIO, "-x", "-f", "svg", "-b", "0", "-o", str(out), str(src)],
                       check=True, capture_output=True, timeout=120)
        svg = out.read_text(encoding="utf-8")
    if raw:
        svg = re.sub(r"<image [^>]*/>", "", svg)          # the bitmap fallback of the text
    else:
        svg = re.sub(r"<switch>.*?</switch>", "", svg, flags=re.S)       # the text fallbacks
    svg = re.sub(r"<g><g></g></g>|<g></g>", "", svg)
    svg = re.sub(r" content=\"[^\"]*\"", "", svg, count=1)
    svg = re.sub(r'id="ge-svg-[^"]*"', 'id="ge-svg"', svg)        # a random id: keep the files stable
    dst.write_text(svg, encoding="utf-8")


def main() -> int:
    if not Path(DRAWIO).exists():
        print("draw.io not found; set DRAWIO", file=sys.stderr)
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    for name, xml in cases().items():
        src = OUT / f"{name}.drawio"
        src.write_text(xml, encoding="utf-8")
        export(src, OUT / f"{name}.ref.svg", raw=name in RAW)
        print(name)
    (OUT / "VERSION").write_text(f"draw.io {drawio_version()}\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
