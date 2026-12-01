# /// script
# dependencies = ["schemdraw==0.23"]
# ///
"""Draw docs/wiring.svg, the wiring diagram in README.md.

Keep it the same as the Connections tables in README.md.
Usage: pipx run docs/wiring.py
"""

import pathlib
import re

import schemdraw
import schemdraw.elements as elm

schemdraw.use("svg")
# Place text with plain baselines, not "dominant-baseline". Safari does not
# apply dominant-baseline to multi-line text, so labels moved up there.
schemdraw.svgconfig.useBatik = True
OUT_FILE = pathlib.Path(__file__).with_name("wiring.svg")

# P1 pins 1-4, top to bottom. The wire colors come from an unofficial
# source. White is drawn gray so that it shows on a white page.
PROBE_WIRES = [
    ("GND", "red", "red"),
    ("GND", "yellow", "#d4a017"),
    ("VCC", "blue", "#1f6fd1"),
    ("OUT", "white", "#9a9a9a"),
]
NOTE_COLOR = "#555"


def slot(index, count):
    """Return the IcPin slot for the index-th pin from the top.

    schemdraw counts slots from the bottom of a side.
    """
    return f"{count - index}/{count}"


def path(d, *points):
    """Draw straight wires through the points, in order."""
    for a, b in zip(points, points[1:]):
        d.add(elm.Line().at(a).to(b))


with schemdraw.Drawing(file=str(OUT_FILE), show=False) as d:
    # schemdraw writes "sans-serif" as "sans", which browsers do not know:
    # Safari then uses a serif font, and the labels overlap. A font list
    # is kept as it is.
    d.config(fontsize=13, unit=2.5, font="Helvetica, Arial, sans-serif")

    probe = d.add(
        elm.Ic(
            size=(2, 4),
            pins=[
                elm.IcPin(side="right", slot=slot(i, 4), anchorname=f"w{i}")
                for i in range(4)
            ],
            leadlen=0,
        )
        .fill("#e5e7eb")
        .label("Probe", "center", fontsize=14)
        .at((0, 0))
    )

    # Pins in connector order, with the pin numbers printed on the adapter.
    adapter = d.add(
        elm.Ic(
            size=(5, 4),
            pins=[
                elm.IcPin(name=name, pin=str(i + 1), side="left", slot=slot(i, 4),
                          anchorname=f"p1_{i}")
                for i, (name, _, _) in enumerate(PROBE_WIRES)
            ]
            + [
                elm.IcPin(name="OUT", pin="1", side="right", slot=slot(0, 3), anchorname="out"),
                elm.IcPin(name="VCC", pin="2", side="right", slot=slot(1, 3), anchorname="vcc"),
                elm.IcPin(name="GND", pin="3", side="right", slot=slot(2, 3), anchorname="gnd"),
            ],
        )
        .fill("#cfe3ff")
        .label("Sensor adapter board", "top", fontsize=14, ofst=0.3)
        .at((6, 0))
    )

    # Say which connector on the adapter is which.
    note_y = adapter.p1_3[1] - 0.9
    d.add(elm.Label().at((adapter.p1_3[0] + 1.6, note_y))
          .label("probe plug (P1)", fontsize=10, color=NOTE_COLOR))
    d.add(elm.Label().at((adapter.gnd[0] - 1.7, note_y))
          .label("3-wire cable (P2)", fontsize=10, color=NOTE_COLOR))

    # Probe cable: each colored wire goes to the pin with the same height.
    for i, (_, color_name, color) in enumerate(PROBE_WIRES):
        start = getattr(probe, f"w{i}")
        end = getattr(adapter, f"p1_{i}")
        d.add(elm.Line(color=color, lw=3).at(start).to(end)
              .label(color_name, "top", fontsize=11, color=NOTE_COLOR, ofst=0.25))

    # VCC is between OUT and GND on P2. The signal and ground paths go
    # around the Nano, so that no wires cross: power goes straight in on the
    # left, the signal comes in at the top, and ground leaves at the bottom.
    nano = d.add(
        elm.Ic(
            size=(7, 3.5),
            pins=[
                elm.IcPin(name="D2", side="top", anchorname="d2"),
                elm.IcPin(name="5V (VBUS)", side="left", anchorname="vbus"),
                elm.IcPin(name="GND", side="bottom", anchorname="gnd"),
            ],
        )
        .fill("#fde68a")
        .label("Arduino\nNano ESP32", "center", fontsize=16, ofst=(0.9, 0))
        .anchor("vbus")
        .at((19, adapter.vcc[1]))
    )

    top_y = nano.d2[1] + 1.5
    gnd_y = nano.gnd[1] - 1
    bend_x = adapter.vcc[0] + 1
    r2_x = nano.d2[0] + 3.5 + 3.5

    # 5 V power: adapter VCC straight to the Nano 5V pin.
    d.add(elm.Line().at(adapter.vcc).to(nano.vbus).label("5 V power", "top", ofst=0.25))

    # Signal: OUT, through 2 kΩ, to D2.
    path(d, adapter.out, (bend_x, adapter.out[1]), (bend_x, top_y))
    r1 = d.add(elm.Resistor().at((bend_x, top_y)).right().length(5)
               .label("2 kΩ", "top", ofst=0.25)
               .label("red-black-black-\nbrown-brown", "bottom", fontsize=10,
                      color=NOTE_COLOR))
    path(d, r1.end, (nano.d2[0], top_y), nano.d2)
    d.add(elm.Label().at((nano.d2[0] - 1.9, (top_y + nano.d2[1]) / 2 - 0.1))
          .label("signal: about 3 V\nwhen the probe is wet", fontsize=10,
                 color=NOTE_COLOR))

    # 10 kΩ from the D2 pin itself to ground. If any wire before D2 breaks,
    # this resistor still pulls D2 low, and the sketch reports "no water".
    d.add(elm.Dot().at(nano.d2))
    path(d, nano.d2, (r2_x, nano.d2[1]))
    d.add(elm.Resistor().at((r2_x, nano.d2[1])).down().toy(gnd_y)
          .label("10 kΩ", "bottom")
          .label("brown-black-black-\nred-brown", "top", fontsize=10,
                 color=NOTE_COLOR))
    d.add(elm.Label().at(((nano.d2[0] + r2_x) / 2, nano.d2[1] + 0.45))
          .label("10 kΩ connects at the D2 pin", fontsize=10, color=NOTE_COLOR))

    # Ground: adapter GND, the 10 kΩ resistor, and the Nano GND pin.
    path(d, adapter.gnd, (bend_x, adapter.gnd[1]), (bend_x, gnd_y), (r2_x, gnd_y))
    path(d, nano.gnd, (nano.gnd[0], gnd_y))
    d.add(elm.Dot().at((nano.gnd[0], gnd_y)))
    d.add(elm.Label().at(((bend_x + r2_x) / 2, gnd_y - 0.45))
          .label("Ground", fontsize=13))

    d.add(elm.Label().at(((probe.w0[0] + r2_x) / 2, gnd_y - 1.4))
          .label("A resistor works either way around. "
                 "A dot shows where wires join.",
                 fontsize=11, color=NOTE_COLOR))

def add_white_background(svg_file):
    """Put a white rectangle behind the drawing.

    Without it the SVG is transparent, and the black lines are almost
    invisible in GitHub's dark theme. A rectangle works in every viewer;
    a CSS background on the <svg> element does not.
    """
    svg = svg_file.read_text()
    x, y, w, h = re.search(r'viewBox="([^"]+)"', svg).group(1).split()
    rect = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="white"/>'
    svg_file.write_text(re.sub(r"(<svg[^>]*>)", r"\1" + rect, svg, count=1))


add_white_background(OUT_FILE)
