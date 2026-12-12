#!/usr/bin/env python3
"""Writes rpm-brands, a small icon font with the marks of the music apps rpm imports from.

The marks are drawn in two ways. The font draws them in one colour, in the same size as the Font
Awesome icons around them, the same way on every head. The logos are the same shapes in the apps' own
colours, for the import window's tiles and title band: a XAML dictionary for the desktop and a table
for the web app, both written from the same files so the two apps draw the same shapes.

The sources are the SVG files in scripts/brands/, one path in one colour each. Where they come from,
and whose marks they are, is in scripts/brands/README.md and in scripts/credits.json.

It writes:

- RPM.Desktop/Assets/Fonts/rpm-brands.ttf, read by the desktop (RpmBrandsFont in Themes/Generic.xaml);
- rpm-web/src/design/fonts/rpm-brands.woff, read by the web app (the 'rpm Brands' face in base.css);
- RPM.Desktop/Themes/BrandMarks.xaml, the logos for the desktop (one DataTemplate per app);
- rpm-web/src/design/brand-marks.generated.ts, the logos for the web app.

Run it after changing a file in scripts/brands/ or the GLYPHS or LOGOS tables below:

    python3 scripts/gen_brand_font.py
"""

import os
import re
import xml.etree.ElementTree as ET

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.recordingPen import RecordingPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.svgLib.path.parser import parse_path
from fontTools.ttLib import TTFont

import workspace

SOURCES = workspace.path("scripts", "brands")
DESKTOP = workspace.path("RPM.Desktop", "Assets", "Fonts", "rpm-brands.ttf")
WEB = os.path.join(workspace.PARENT, "rpm-web", "src", "design", "fonts", "rpm-brands.woff")
DESKTOP_LOGOS = workspace.path("RPM.Desktop", "Themes", "BrandMarks.xaml")
WEB_LOGOS = os.path.join(workspace.PARENT, "rpm-web", "src", "design", "brand-marks.generated.ts")

# Each mark, its code point (Private Use Area), and the file it is drawn from. The code points are
# named in MigrationDialog.xaml and MigrationWindow.svelte; change both when one changes here.
GLYPHS = [
    ("musicbee", 0xE001, "musicbee.svg"),
    ("applemusic", 0xE002, "applemusic.svg"),
    ("jellyfin", 0xE003, "jellyfin.svg"),
    ("plex", 0xE004, "plex.svg"),
    ("navidrome", 0xE005, "navidrome.svg"),
    ("ibroadcast", 0xE006, "ibroadcast.svg"),
]

# How each logo is drawn in colour: its square (None for a mark that is its own shape), the colour of
# the mark, and how much of the 24 by 24 box the mark fills. A colour is "#RRGGBB", or two colours as a
# gradient, down or from the top left corner. The colours are the apps' own, taken from their icons.
# Each entry also names the app as the desktop (SourceKind) and the web app (SourceKind) call it.
LOGOS = {
    "musicbee": dict(desktop="MusicBee", web="musicbee", square=("#FFD21F", "#F0B400", "down"), fill="#141414", share=0.84),
    "applemusic": dict(desktop="ITunes", web="itunes", square=None, fill=("#FB5C74", "#FA233B", "down"), share=1.0),
    "jellyfin": dict(desktop="Jellyfin", web="jellyfin", square=None, fill=("#AA5CC3", "#00A4DC", "corner"), share=0.96),
    "plex": dict(desktop="Plex", web="plex", square=("#2B2B2B", "#161616", "down"), fill="#E5A00D", share=0.66),
    "navidrome": dict(desktop="Navidrome", web="navidrome", square=None, fill=("#8F92F2", "#5B5FD5", "corner"), share=0.96),
    "ibroadcast": dict(desktop="IBroadcast", web="ibroadcast", square=("#3A3C3B", "#232524", "down"), fill="#D1D3D3", share=0.80),
}

# The box a logo is drawn in, and the corner of its square: the corner of an app icon.
BOX = 24
CORNER = 5.5

# Font Awesome's proportions: the em is the full height of an icon, with an eighth of it below the
# baseline. The marks are fitted into that square and centred, so they line up with the icons beside them.
EM = 1000
DESCENT = 125
MARGIN = 40


def matrix(transform: str):
    """The SVG transform attribute as an affine matrix (a, b, c, d, e, f)."""
    m = (1, 0, 0, 1, 0, 0)
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", transform or ""):
        v = [float(x) for x in re.split(r"[\s,]+", args.strip()) if x]
        if name == "translate":
            t = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0)
        elif name == "scale":
            t = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        elif name == "matrix":
            t = tuple(v)
        else:
            raise ValueError(f"transform {name} is not handled")
        m = multiply(m, t)
    return m


def multiply(m, t):
    a, b, c, d, e, f = m
    a2, b2, c2, d2, e2, f2 = t
    return (a * a2 + c * b2, b * a2 + d * b2, a * c2 + c * d2, b * c2 + d * d2, a * e2 + c * f2 + e, b * e2 + d * f2 + f)


def outline(file: str) -> RecordingPen:
    """Every path of the SVG, with the transforms of its groups, in SVG coordinates."""
    recording = RecordingPen()

    def walk(element, m):
        m = multiply(m, matrix(element.get("transform")))
        if element.tag.endswith("path") and element.get("d"):
            parse_path(element.get("d"), TransformPen(recording, m))
        for child in element:
            walk(child, m)

    walk(ET.parse(file).getroot(), (1, 0, 0, 1, 0, 0))
    return recording


def glyph(recording: RecordingPen):
    """The outline fitted into the em square, turned the right way up, as a TrueType glyph."""
    bounds = BoundsPen(None)
    recording.replay(bounds)
    x0, y0, x1, y1 = bounds.bounds
    size = EM - 2 * MARGIN
    scale = size / max(x1 - x0, y1 - y0)
    width, height = (x1 - x0) * scale, (y1 - y0) * scale
    # SVG y runs down and font y runs up, so y is flipped around the top of the shape.
    left = (EM - width) / 2 - x0 * scale
    top = EM - DESCENT - MARGIN - (size - height) / 2 + y0 * scale
    pen = TTGlyphPen(None)
    recording.replay(TransformPen(Cu2QuPen(pen, max_err=1.0, reverse_direction=True), (scale, 0, 0, -scale, left, top)))
    return pen.glyph()


def logo_path(recording: RecordingPen, share: float) -> str:
    """The outline fitted into the middle of the logo box at share of its size, as SVG path data. SVG and
    XAML both draw y downwards, so nothing is flipped."""
    bounds = BoundsPen(None)
    recording.replay(bounds)
    x0, y0, x1, y1 = bounds.bounds
    size = BOX * share
    scale = size / max(x1 - x0, y1 - y0)
    left = (BOX - (x1 - x0) * scale) / 2 - x0 * scale
    top = (BOX - (y1 - y0) * scale) / 2 - y0 * scale
    pen = SVGPathPen(None, ntos=lambda v: f"{v:.3f}".rstrip("0").rstrip("."))
    recording.replay(TransformPen(pen, (scale, 0, 0, scale, left, top)))
    return pen.getCommands()


def even_odd(file: str) -> bool:
    """Whether the file fills its shape by the even-odd rule. Without the attribute SVG uses non-zero."""
    return any(e.get("fill-rule") == "evenodd" for e in ET.parse(file).getroot().iter() if e.tag.endswith("path"))


def xaml_brush(paint) -> str:
    if isinstance(paint, str):
        return f'"#FF{paint[1:].upper()}"'
    start, end, way = paint
    to = "0,1" if way == "down" else "1,1"
    return (f'<LinearGradientBrush StartPoint="0,0" EndPoint="{to}">'
            f'<GradientStop Color="#FF{start[1:].upper()}" Offset="0"/><GradientStop Color="#FF{end[1:].upper()}" Offset="1"/>'
            f'</LinearGradientBrush>')


def write_desktop_logos(logos):
    out = [
        "<!-- Generated by scripts/gen_brand_font.py in the rpm repo from scripts/brands. Do not edit by hand. -->",
        '<ResourceDictionary xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"',
        '                    xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml">',
        "",
        "  <!-- The logos of the apps rpm imports from, in their own colours. Each one fills its box; give the",
        "       ContentPresenter that shows it a width and a height. -->",
    ]
    for name, look, d, odd in logos:
        out.append(f'  <DataTemplate x:Key="BrandMark{look["desktop"]}">')
        out.append('    <Viewbox Stretch="Uniform">')
        out.append(f'      <Canvas Width="{BOX}" Height="{BOX}">')
        if look["square"]:
            brush = xaml_brush(look["square"])
            out.append(f'        <Rectangle Width="{BOX}" Height="{BOX}" RadiusX="{CORNER}" RadiusY="{CORNER}">')
            out.append(f"          <Rectangle.Fill>{brush}</Rectangle.Fill>")
            out.append("        </Rectangle>")
        rule = "F0 " if odd else "F1 "
        if isinstance(look["fill"], str):
            out.append(f'        <Path Fill={xaml_brush(look["fill"])} Data="{rule}{d}"/>')
        else:
            out.append(f'        <Path Data="{rule}{d}">')
            out.append(f'          <Path.Fill>{xaml_brush(look["fill"])}</Path.Fill>')
            out.append("        </Path>")
        out.append("      </Canvas>")
        out.append("    </Viewbox>")
        out.append("  </DataTemplate>")
    out.append("</ResourceDictionary>")
    with open(DESKTOP_LOGOS, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def web_paint(paint) -> str:
    if isinstance(paint, str):
        return f"'{paint.lower()}'"
    start, end, way = paint
    return f"{{ from: '{start.lower()}', to: '{end.lower()}', corner: {'true' if way == 'corner' else 'false'} }}"


def write_web_logos(logos):
    out = [
        "// Generated by scripts/gen_brand_font.py in the rpm repo from scripts/brands. Do not edit by hand.",
        "",
        "// A gradient from the top down, or from the top left corner.",
        "export interface BrandPaint {",
        "  from: string;",
        "  to: string;",
        "  corner: boolean;",
        "}",
        "",
        f"// A logo in a {BOX} by {BOX} box: its square with rounded corners, or null for a mark that is its own shape;",
        "// the paint of the mark; the outline, already placed in the box.",
        "export interface BrandLogo {",
        "  square: BrandPaint | null;",
        "  fill: string | BrandPaint;",
        "  d: string;",
        "  evenOdd: boolean;",
        "}",
        "",
        f"export const BRAND_BOX = {BOX};",
        f"export const BRAND_CORNER = {CORNER};",
        "",
        "export const BRAND_LOGOS = {",
    ]
    for name, look, d, odd in logos:
        square = web_paint(look["square"]) if look["square"] else "null"
        out.append(f"  {look['web']}: {{")
        out.append(f"    square: {square},")
        out.append(f"    fill: {web_paint(look['fill'])},")
        out.append(f"    d: '{d}',")
        out.append(f"    evenOdd: {'true' if odd else 'false'},")
        out.append("  },")
    out.append("} as const satisfies Record<string, BrandLogo>;")
    with open(WEB_LOGOS, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def main():
    names = [".notdef"] + [name for name, _, _ in GLYPHS]
    glyphs = {".notdef": TTGlyphPen(None).glyph()}
    for name, _, file in GLYPHS:
        glyphs[name] = glyph(outline(os.path.join(SOURCES, file)))

    fb = FontBuilder(EM, isTTF=True)
    fb.setupGlyphOrder(names)
    fb.setupCharacterMap({code: name for name, code, _ in GLYPHS})
    fb.setupGlyf(glyphs)
    table = fb.font["glyf"]
    for name in names:
        table[name].recalcBounds(table)
    fb.setupHorizontalMetrics({name: (EM if name != ".notdef" else 0, getattr(table[name], "xMin", 0)) for name in names})
    fb.setupHorizontalHeader(ascent=EM - DESCENT, descent=-DESCENT)
    fb.setupNameTable({"familyName": "rpm Brands", "styleName": "Regular"})
    fb.setupOS2(sTypoAscender=EM - DESCENT, sTypoDescender=-DESCENT, usWinAscent=EM - DESCENT, usWinDescent=DESCENT)
    fb.setupPost()
    fb.font.save(DESKTOP)

    web = TTFont(DESKTOP)
    web.flavor = "woff"
    web.save(WEB)

    logos = []
    for name, _, file in GLYPHS:
        source = os.path.join(SOURCES, file)
        look = LOGOS[name]
        logos.append((name, look, logo_path(outline(source), look["share"]), even_odd(source)))
    write_desktop_logos(logos)
    write_web_logos(logos)
    print(f"wrote {DESKTOP}\nwrote {WEB}\nwrote {DESKTOP_LOGOS}\nwrote {WEB_LOGOS}")


if __name__ == "__main__":
    main()
