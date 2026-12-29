#!/usr/bin/env python3

import html
import io
import math
import os
import tempfile
import zipfile
from pathlib import Path

import shapefile  
# installed with: python3 -m pip install pyshp

DOWNLOADS = Path.home() / "Downloads"
CITIES_ZIP = DOWNLOADS / "cities500.zip"
COUNTRIES_ZIP = DOWNLOADS / "countries.zip"
OUTPUT = Path("page.html")

VIEWS = [
    ("Front", 0, 0),
    ("East", 90, 0),
    ("Back", 180, 0),
    ("West", -90, 0),
    ("North", 0, 55),
    ("South", 0, -55),
]

# Use population only to control visual prominence; locations are the
# GeoNames latitude/longitude coordinates.
MIN_RADIUS = 0.004
MAX_RADIUS = 0.018


def check_inputs():
    missing = [str(p) for p in (CITIES_ZIP, COUNTRIES_ZIP) if not p.is_file()]
    if missing:
        raise SystemExit(
            "Missing input file(s):\n  " + "\n  ".join(missing) +
            "\n\nExpected both ZIP files in ~/Downloads."
        )


def iter_cities():
    with zipfile.ZipFile(CITIES_ZIP) as archive:
        txt_name = next(
            (n for n in archive.namelist() if n.lower().endswith(".txt")),
            None,
        )
        if not txt_name:
            raise RuntimeError("No .txt file found inside cities500.zip")

        with archive.open(txt_name) as raw:
            for line in io.TextIOWrapper(raw, encoding="utf-8"):
                fields = line.rstrip("\n").split("\t")
                if len(fields) < 15:
                    continue
                try:
                    lat = float(fields[4])
                    lon = float(fields[5])
                    population = int(fields[14] or 0)
                except ValueError:
                    continue

                name = fields[1].strip() or fields[2].strip() or "Settlement"
                country = fields[8].strip() if len(fields) > 8 else ""
                yield name, country, lat, lon, max(0, population)


def country_shapes():
    # Extract the shapefile components because pyshp expects a shared basename.
    temp = tempfile.TemporaryDirectory(prefix="globe-countries-")
    with zipfile.ZipFile(COUNTRIES_ZIP) as archive:
        archive.extractall(temp.name)

    shp_files = list(Path(temp.name).rglob("*.shp"))
    if not shp_files:
        temp.cleanup()
        raise RuntimeError("No .shp file found inside countries.zip")

    reader = shapefile.Reader(str(shp_files[0]), encoding="utf-8")
    return temp, reader


def normalize(v):
    length = math.sqrt(sum(x * x for x in v))
    return tuple(x / length for x in v)


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def lonlat_xyz(lon_deg, lat_deg):
    lon = math.radians(lon_deg)
    lat = math.radians(lat_deg)
    return (
        math.cos(lat) * math.cos(lon),
        math.sin(lat),
        math.cos(lat) * math.sin(lon),
    )


def view_basis(lon_deg, lat_deg):
    view = normalize(lonlat_xyz(lon_deg, lat_deg))
    right = normalize(cross((0, 1, 0), view))
    up = normalize(cross(view, right))
    return view, right, up


def project(lon, lat, basis):
    view, right, up = basis
    p = lonlat_xyz(lon, lat)
    depth = dot(p, view)
    if depth <= 0:
        return None
    return dot(p, right), -dot(p, up)


def fmt(n):
    return f"{n:.5f}"


def border_svg(reader, basis):
    paths = []

    for shape in reader.shapes():
        points = shape.points
        starts = list(shape.parts) + [len(points)]

        for part_i in range(len(starts) - 1):
            part = points[starts[part_i]:starts[part_i + 1]]
            segment = []

            def flush():
                if len(segment) >= 2:
                    d = "M " + " L ".join(f"{fmt(x)} {fmt(y)}" for x, y in segment)
                    paths.append(f'<path d="{d}"/>')
                segment.clear()

            for lon, lat in part:
                xy = project(lon, lat, basis)
                if xy is None:
                    flush()
                else:
                    segment.append(xy)
            flush()

    return "\n".join(paths)


def city_svg(cities, basis):
    dots = []
    for name, country, lat, lon, population in cities:
        if population <= 500_000:
            continue

        xy = project(lon, lat, basis)
        if xy is None:
            continue

        label = html.escape(
            f"{name}, {country}; population {population:,}",
            quote=True,
        )

        dots.append(
            f'<circle cx="{fmt(xy[0])}" cy="{fmt(xy[1])}" '
            f'r="0.0015px" fill="#ffe98a" fill-opacity="0.8" '
            f'class="settlement"><title>{label}</title></circle>'
        )
    return "\n".join(dots)



def svg_for_view(name, lon, lat, cities, reader):
    basis = view_basis(lon, lat)
    borders = border_svg(reader, basis)
    dots = city_svg(cities, basis)

    return f"""<svg viewBox="-1.04 -1.04 2.08 2.08"
      role="img" aria-label="{html.escape(name)} globe view">
      <defs>
        <radialGradient id="ocean-{html.escape(name)}" cx="34%" cy="28%" r="75%">
          <stop offset="0" stop-color="#152335"/>
          <stop offset="1" stop-color="#020711"/>
        </radialGradient>
        <clipPath id="clip-{html.escape(name)}">
          <circle cx="0" cy="0" r="1"/>
        </clipPath>
      </defs>
      <circle cx="0" cy="0" r="1" fill="url(#ocean-{html.escape(name)})"/>
      <g clip-path="url(#clip-{html.escape(name)})">
        <g class="borders">{borders}</g>
        <g class="dots">{dots}</g>
      </g>
      <circle cx="0" cy="0" r="1" class="limb"/>
    </svg>"""


def main():
    check_inputs()
    cities = list(iter_cities())
    temp, reader = country_shapes()

    try:
        panels = []
        for i, (name, lon, lat) in enumerate(VIEWS):
            panels.append(
                f'<div class="earth-view" aria-label="{html.escape(name)}">'
                f'{svg_for_view(name, lon, lat, cities, reader)}'
                f'</div>'
            )

        radios = "\n".join(
            f'<input type="radio" name="view" id="v{i}" '
            f'{"checked" if i == 0 else ""}>'
            for i in range(len(VIEWS))
        )
        labels = "\n".join(
            f'<label for="v{i}">{html.escape(name)}</label>'
            for i, (name, _, _) in enumerate(VIEWS)
        )
        show_rules = "\n".join(
            f'#v{i}:checked ~ .views .earth-view:nth-child({i + 1})'
            ' { display: block; }'
            for i in range(len(VIEWS))
        )
        active_rules = "\n".join(
            f'#v{i}:checked ~ .controls label[for="v{i}"]'
            ' { background:#28583b; color:#fff; }'
            for i in range(len(VIEWS))
        )

        document = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Settlements at Night — Globe</title>
<style>
* {{ box-sizing:border-box; }}
body {{
  min-height:100vh; margin:0; display:grid; place-items:center;
  background:radial-gradient(ellipse at center,#111b20,#030609 72%);
  color:#e8f0e9; font:16px/1.5 system-ui,sans-serif;
}}
.widget {{ display:grid; justify-items:center; gap:1.2rem; padding:1rem; }}
.widget input {{
  position:absolute; width:1px; height:1px; opacity:0;
}}
.views {{
  width:min(86vw,680px); aspect-ratio:1; display:grid; place-items:center;
}}
.earth-view {{
  display:none; width:100%; height:100%;
  filter:drop-shadow(0 22px 30px rgb(0 0 0 / .65));
}}
.earth-view svg {{ width:100%; height:100%; display:block; }}
.borders path {{
  fill:none; stroke:#5dca78; stroke-opacity:.82;
  stroke-width:.0028;
}}
.settlement {{ filter:none; }}
.limb {{ fill:none; stroke:#6fbd84; stroke-opacity:.45; stroke-width:.006; }}
.controls {{ display:flex; flex-wrap:wrap; justify-content:center; gap:.55rem; }}
.controls label {{
  padding:.55rem .95rem; border-radius:999px;
  background:#18221d; color:#c8d6ca; cursor:pointer;
}}
{show_rules}
{active_rules}
#v0:focus-visible ~ .controls label[for="v0"] {{ outline:2px solid white; }}
.caption {{ color:#aab7ac; font-size:.8rem; text-align:center; }}
</style>
</head>
<body>
<main class="widget">
  {radios}
  <div class="views">{''.join(panels)}</div>
  <div class="controls" aria-label="Choose globe view">{labels}</div>
  <div class="caption">Settlement locations · dot prominence scaled by population<br>
  GeoNames cities500 · country outlines from Natural Earth</div>
</main>
</body>
</html>
"""
        OUTPUT.write_text(document, encoding="utf-8")
        print(f"Created {OUTPUT} using {len(cities):,} GeoNames settlements.")
        print("Note: six static SVG views may make the HTML file large.")
    finally:
        temp.cleanup()


if __name__ == "__main__":
    main()
