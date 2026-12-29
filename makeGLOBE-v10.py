#!/usr/bin/env python3

import csv
import html
import io
import math
import tempfile
import zipfile
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit

import shapefile  # Install with: python3 -m pip install pyshp

DOWNLOADS = Path.home() / "Downloads"
CITIES_ZIP = DOWNLOADS / "cities500.zip"
COUNTRIES_ZIP = DOWNLOADS / "countries.zip"
OUTPUT = Path("pagev10.html")

LONGITUDES = list(range(0, 360, 5))
LATITUDES = list(range(-85, 86, 5))

DOT_RADIUS = 0.0003
DOT_SPACING = 0.001
MAX_DOT_OFFSET = 0.002
EVENTS_FILE = Path(__file__).with_name("events.csv")

# events.csv format:
# name,latitude,longitude,url
# Example line: Paris,48.8566,2.3522,https://en.wikipedia.org/wiki/Paris


def load_events():
    events = []
    with EVENTS_FILE.open("r", encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            try:
                events.append((
                    row["name"].strip(),
                    float(row["latitude"]),
                    float(row["longitude"]),
                    row.get("url", "").strip(),
                ))
            except (KeyError, ValueError):
                continue
    return events


def safe_event_url(url):
    """Allow web links and same-page fragment links only."""
    if url.startswith("#"):
        return url
    try:
        if urlsplit(url).scheme.lower() in {"http", "https"}:
            return url
    except ValueError:
        pass
    return ""


def event_svg(events, basis):
    marks = []
    for name, lat, lon, url in events:
        xy = project(lon, lat, basis)
        if xy is None:
            continue

        title = html.escape(
            f"{name}; latitude {fmt(lat)}, longitude {fmt(lon)}",
            quote=True,
        )
        safe_url = html.escape(safe_event_url(url), quote=True)

        circle = (
            f'<circle cx="{fmt(xy[0])}" cy="{fmt(xy[1])}" '
            f'r="{DOT_RADIUS}" fill="#ff3030"/>'
        )

        if safe_url:
            marks.append(
                f'<a href="{safe_url}" target="_blank" '
                f'rel="noopener noreferrer">'
                f'<title>{title}</title>{circle}</a>'
            )
        else:
            marks.append(
                f'<circle cx="{fmt(xy[0])}" cy="{fmt(xy[1])}" '
                f'r="{DOT_RADIUS}" fill="#ff3030">'
                f'<title>{title}</title></circle>'
            )

    return "\n".join(marks)


def check_inputs():
    missing = [
        str(path)
        for path in (CITIES_ZIP, COUNTRIES_ZIP)
        if not path.is_file()
    ]
    if missing:
        raise SystemExit(
            "Missing input file(s):\n  " + "\n  ".join(missing)
            + "\n\nExpected both ZIP files in ~/Downloads."
        )


def iter_cities():
    with zipfile.ZipFile(CITIES_ZIP) as archive:
        txt_name = next(
            (name for name in archive.namelist()
             if name.lower().endswith(".txt")),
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
    temp = tempfile.TemporaryDirectory(prefix="globe-countries-")
    with zipfile.ZipFile(COUNTRIES_ZIP) as archive:
        archive.extractall(temp.name)

    shp_files = list(Path(temp.name).rglob("*.shp"))
    if not shp_files:
        temp.cleanup()
        raise RuntimeError("No .shp file found inside countries.zip")

    reader = shapefile.Reader(str(shp_files[0]), encoding="utf-8")
    return temp, reader


def normalize(vector):
    length = math.sqrt(sum(value * value for value in vector))
    return tuple(value / length for value in vector)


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
    right = normalize(cross(view, (0, 1, 0)))
    up = normalize(cross(right, view))
    return view, right, up


def project(lon, lat, basis):
    view, right, up = basis
    point = lonlat_xyz(lon, lat)
    if dot(point, view) <= 0:
        return None
    return dot(point, right), -dot(point, up)


def fmt(number):
    return f"{number:.4f}".rstrip("0").rstrip(".")


def border_svg(reader, basis):
    paths = []

    for shape in reader.shapes():
        points = shape.points
        starts = list(shape.parts) + [len(points)]

        for part_index in range(len(starts) - 1):
            part = points[starts[part_index]:starts[part_index + 1]]
            segment = []

            def flush():
                if len(segment) >= 2:
                    d = "M " + " L ".join(
                        f"{fmt(x)} {fmt(y)}" for x, y in segment
                    )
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


def candidate_offsets():
    yield 0.0, 0.0
    rings = int(MAX_DOT_OFFSET / DOT_SPACING)

    for ring in range(1, rings + 1):
        for index in range(8 * ring):
            angle = 2 * math.pi * index / (8 * ring)
            yield (
                ring * DOT_SPACING * math.cos(angle),
                ring * DOT_SPACING * math.sin(angle),
            )


def city_svg(cities, basis):
    visible = []
    for name, country, lat, lon, population in cities:
        if population < 1_000_000:
            continue
        xy = project(lon, lat, basis)
        if xy is not None:
            visible.append((population, name, country, lat, lon, xy))

    visible.sort(reverse=True, key=lambda item: item[0])

    dots = []
    occupied = defaultdict(list)

    def cell_for(x, y):
        return math.floor(x / DOT_SPACING), math.floor(y / DOT_SPACING)

    def is_free(x, y):
        gx, gy = cell_for(x, y)
        for cx in range(gx - 1, gx + 2):
            for cy in range(gy - 1, gy + 2):
                for ox, oy in occupied[(cx, cy)]:
                    if (x - ox) ** 2 + (y - oy) ** 2 < DOT_SPACING ** 2:
                        return False
        return True

    for population, name, country, lat, lon, (x, y) in visible:
        label = html.escape(
            f"{name}, {country}; population {population:,}; "
            f"latitude {fmt(lat)}, longitude {fmt(lon)}",
            quote=True,
        )

        for _ in range(population // 1_000_000):
            placed = None
            for dx, dy in candidate_offsets():
                candidate = (x + dx, y + dy)
                if is_free(*candidate):
                    placed = candidate
                    break

            if placed is None:
                continue

            occupied[cell_for(*placed)].append(placed)
            dots.append(
                f'<circle cx="{fmt(placed[0])}" cy="{fmt(placed[1])}" '
                f'r="{DOT_RADIUS}" fill="#ffe98a" fill-opacity="0.85">'
                f'<title>{label}</title></circle>'
            )

    return "\n".join(dots)


def svg_for_view(index, lon, lat, cities, reader, events):
    basis = view_basis(lon, lat)
    borders = border_svg(reader, basis)
    dots = city_svg(cities, basis)
    event_marks = event_svg(events, basis)

    return f"""<svg viewBox="-1.04 -1.04 2.08 2.08"
      role="img" aria-label="Globe view at longitude {lon} degrees,
      latitude {lat} degrees">
      <defs>
        <radialGradient id="ocean-{index}" cx="34%" cy="28%" r="75%">
          <stop offset="0" stop-color="#071526"/>
          <stop offset="1" stop-color="#01050d"/>
        </radialGradient>
        <clipPath id="clip-{index}">
          <circle cx="0" cy="0" r="1"/>
        </clipPath>
      </defs>
      <circle cx="0" cy="0" r="1" fill="url(#ocean-{index})"/>
      <g clip-path="url(#clip-{index})">
        <g class="borders">{borders}</g>
        <g class="dots">{dots}</g>
        <g class="events">{event_marks}</g>
      </g>
      <circle cx="0" cy="0" r="1" class="limb"/>
    </svg>"""


def main():
    events = load_events()
    print(events[0] if events else "No events loaded")
    check_inputs()
    cities = list(iter_cities())
    temp, reader = country_shapes()

    try:
        view_positions = [
            (lat, lon)
            for lat in LATITUDES
            for lon in LONGITUDES
        ]
        position_to_index = {
            position: index for index, position in enumerate(view_positions)
        }

        radios = "\n".join(
            f'<input type="radio" name="view" id="v{i}" '
            f'{"checked" if i == 0 else ""}>'
            for i in range(len(view_positions))
        )

        zoom_radios = """
  <input type="radio" name="zoom" id="z1" checked>
  <input type="radio" name="zoom" id="z2">
  <input type="radio" name="zoom" id="z3">
  <input type="radio" name="zoom" id="z4">
"""

        panels = []
        controls = []

        for i, (lat, lon) in enumerate(view_positions):
            panels.append(
                f'<div class="earth-view">'
                f'{svg_for_view(i, lon, lat, cities, reader, events)}'
                f'</div>'
            )

            prev_index = position_to_index[(lat, (lon - 5) % 360)]
            next_index = position_to_index[(lat, (lon + 5) % 360)]

            buttons = [
                f'<label class="nav" data-step="{i}" for="v{prev_index}">'
                f'&lt;</label>',
                f'<label class="nav" data-step="{i}" for="v{next_index}">'
                f'&gt;</label>',
            ]

            if lat < LATITUDES[-1]:
                up_index = position_to_index[(lat + 5, lon)]
                buttons.append(
                    f'<label class="nav" data-step="{i}" for="v{up_index}">'
                    f'↑</label>'
                )
            if lat > LATITUDES[0]:
                down_index = position_to_index[(lat - 5, lon)]
                buttons.append(
                    f'<label class="nav" data-step="{i}" for="v{down_index}">'
                    f'↓</label>'
                )

            controls.extend(buttons)

        panels_html = "\n".join(panels)
        controls_html = "\n".join(controls)

        view_rules = "\n".join(
            f'#v{i}:checked ~ .views .earth-view:nth-child({i + 1})'
            ' { display:block; }'
            for i in range(len(view_positions))
        )
        nav_rules = "\n".join(
            f'#v{i}:checked ~ .controls .nav[data-step="{i}"]'
            ' { display:inline-block; }'
            for i in range(len(view_positions))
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
.widget {{ display:grid; justify-items:center; gap:1rem; padding:1rem; }}
.widget input {{
  position:absolute; width:1px; height:1px; opacity:0;
}}
.views {{
  width:100vw; height:100svh; display:grid;
  place-items:center; overflow:hidden;
}}
.earth-view {{
  display:none; width:min(86vw,680px); height:min(86vw,680px);
  filter:drop-shadow(0 22px 30px rgb(0 0 0 / .65));
}}
.earth-view svg {{
  width:100%; height:100%; display:block;
  transition:transform .2s ease;
}}
.borders path {{
  fill:none; stroke:#5dca78; stroke-opacity:.95; stroke-width:.00006;
}}
/* .limb {{ fill:none; stroke:#6fbd84; stroke-opacity:.45; stroke-width:.006; }} */
.limb {{
  fill: none;
  pointer-events: none;
}}
.controls {{
  position:fixed; top:1rem; left:1rem; z-index:1000;
  display:flex; flex-wrap:wrap; align-items:center;
  justify-content:flex-start; gap:.5rem; opacity:.45;
}}
.controls label {{
  min-width:2.5rem; padding:.45rem .8rem; border-radius:999px;
  background:#24101d; color:#ff6b35; cursor:pointer;
  text-align:center; user-select:none;
  text-shadow:0 0 6px #ff2f8f, 0 0 12px #ff2f8f;
  box-shadow:0 0 8px #ff2f8f;
}}
.controls .nav {{ display:none; }}
{nav_rules}

#z1:checked ~ .views svg {{ transform:scale(8); }}
#z2:checked ~ .views svg {{ transform:scale(16); }}
#z3:checked ~ .views svg {{ transform:scale(32); }}
#z4:checked ~ .views svg {{ transform:scale(64); }}

.controls .zoom-minus,
.controls .zoom-plus {{ display:none; }}
#z1:checked ~ .controls .zoom-plus[for="z2"] {{ display:inline-block; }}
#z2:checked ~ .controls .zoom-minus[for="z1"],
#z2:checked ~ .controls .zoom-plus[for="z3"] {{ display:inline-block; }}
#z3:checked ~ .controls .zoom-minus[for="z2"],
#z3:checked ~ .controls .zoom-plus[for="z4"] {{ display:inline-block; }}
#z4:checked ~ .controls .zoom-minus[for="z3"] {{ display:inline-block; }}

{view_rules}
.caption {{ color:#aab7ac; font-size:.8rem; text-align:center; }}
</style>
</head>
<body>
<main class="widget">
  {radios}
  {zoom_radios}
  <div class="views">{panels_html}</div>
  <div class="controls" aria-label="Globe controls">
    {controls_html}
    <label class="zoom-minus" for="z1">−</label>
    <label class="zoom-minus" for="z2">−</label>
    <label class="zoom-minus" for="z3">−</label>
    <label class="zoom-plus" for="z2">+</label>
    <label class="zoom-plus" for="z3">+</label>
    <label class="zoom-plus" for="z4">+</label>
  </div>
</main>
</body>
</html>
"""
        OUTPUT.write_text(document, encoding="utf-8")
        print(f"Created {OUTPUT} using {len(cities):,} settlements.")
        print(f"Generated {len(view_positions):,} static views; no JavaScript used.")
    finally:
        temp.cleanup()


if __name__ == "__main__":
    main()
