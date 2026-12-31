"""Fetch Bolivia's zones, districts and municipalities from OpenStreetMap into dbt seeds.

Writes three seeds, reviewed and versioned with the repo:

- pipelines/dbt/seeds/osm_zones.csv: every place=suburb|quarter|neighbourhood in Bolivia,
  one row each, with its centre point and the municipality and department it lies in.
  Zones are mostly mapped as points.
- pipelines/dbt/seeds/osm_districts.csv: administrative areas at admin_level 9 and 10 (city
  districts such as La Paz's macrodistritos, rural cantons), with the outline as WKT and the
  municipality and department they lie in.
- pipelines/dbt/seeds/osm_municipalities.csv: the municipalities (admin_level 8) with their
  department and a simplified outline (about 75 m precision), so listings can be placed in one.

Municipality and department outlines are used at full detail to place zones and districts,
then only the simplified municipality outlines are kept (the full ones are ~14 MB).

Data © OpenStreetMap contributors, available under the Open Database License (ODbL).
Publishing anything derived from it needs that credit; a published derived database must
be shared under the ODbL too.

Three Overpass API requests in total, with an identifying user agent. Run it only when
fresher maps are wanted:

    uv run python pipelines/ingestion/reference/fetch_osm_zones.py
"""

from __future__ import annotations

import csv
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SEEDS = REPO / "pipelines/dbt/seeds"
OVERPASS = "https://overpass-api.de/api/interpreter"
USER_AGENT = "BoliviaRealEstateResearch/1.0 (zone reference data)"
BOLIVIA = 'area["ISO3166-1"="BO"]["admin_level"="2"]->.bo;'
DEPARTMENTS = {"Beni", "Chuquisaca", "Cochabamba", "La Paz", "Oruro", "Pando", "Potosí", "Santa Cruz", "Tarija"}
SIMPLIFY_DEGREES = 0.0007  # about 75 m: enough to tell which municipality a point is in
SAMPLE_VERTICES = 25  # vertices of an outline tested to decide which larger area holds it

ZONES_QUERY = BOLIVIA + """
(
  node["place"~"^(suburb|quarter|neighbourhood)$"]["name"](area.bo);
  way["place"~"^(suburb|quarter|neighbourhood)$"]["name"](area.bo);
  relation["place"~"^(suburb|quarter|neighbourhood)$"]["name"](area.bo);
);
out center tags;
"""

DISTRICTS_QUERY = BOLIVIA + """
relation["boundary"="administrative"]["admin_level"~"^(9|10)$"]["name"](area.bo);
out geom;
"""

AREAS_QUERY = BOLIVIA + """
relation["boundary"="administrative"]["admin_level"~"^(4|8)$"]["name"](area.bo);
out geom;
"""

Ring = list[tuple[float, float]]  # (lon, lat), closed


def overpass(query: str) -> list[dict]:
    body = urllib.parse.urlencode({"data": "[out:json][timeout:300];" + query}).encode()
    request = urllib.request.Request(OVERPASS, data=body, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=330) as response:
        return json.load(response)["elements"]


def point(element: dict) -> tuple[float, float] | None:
    """(lon, lat) of a node or of an element's centre."""
    if "lat" in element:
        return element["lon"], element["lat"]
    if "center" in element:
        return element["center"]["lon"], element["center"]["lat"]
    return None


def rings(element: dict) -> list[Ring]:
    """Join a relation's outer ways end to end into closed rings."""
    pieces = [
        [(round(p["lon"], 5), round(p["lat"], 5)) for p in m["geometry"]]
        for m in element.get("members", [])
        if m.get("type") == "way" and m.get("role") in ("outer", "") and m.get("geometry")
    ]
    closed = []
    while pieces:
        ring = pieces.pop(0)
        while ring[0] != ring[-1]:
            for i, piece in enumerate(pieces):
                if piece[0] == ring[-1]:
                    ring += piece[1:]
                elif piece[-1] == ring[-1]:
                    ring += piece[-2::-1]
                else:
                    continue
                pieces.pop(i)
                break
            else:
                break  # the outline has a gap; drop this ring
        if ring[0] == ring[-1] and len(ring) >= 4:
            closed.append(ring)
    return closed


def simplify(ring: Ring, tolerance: float) -> Ring:
    """Douglas-Peucker on a closed ring; keeps at least a triangle."""
    def perpendicular(p, a, b):
        (x, y), (x1, y1), (x2, y2) = p, a, b
        dx, dy = x2 - x1, y2 - y1
        if dx == dy == 0:
            return ((x - x1) ** 2 + (y - y1) ** 2) ** 0.5
        return abs(dy * x - dx * y + x2 * y1 - y2 * x1) / (dx * dx + dy * dy) ** 0.5

    keep = {0, len(ring) - 1}
    stack = [(0, len(ring) - 1)]
    while stack:
        start, end = stack.pop()
        best, index = 0.0, None
        for i in range(start + 1, end):
            d = perpendicular(ring[i], ring[start], ring[end])
            if d > best:
                best, index = d, i
        if index is not None and best > tolerance:
            keep.add(index)
            stack += [(start, index), (index, end)]
    out = [ring[i] for i in sorted(keep)]
    if len(out) < 4:  # a closed ring needs three distinct points
        step = max(1, (len(ring) - 1) // 3)
        out = [ring[0], ring[step], ring[2 * step], ring[0]]
    return out


def wkt(polygons: list[Ring]) -> str:
    parts = ["((" + ", ".join(f"{lon} {lat}" for lon, lat in ring) + "))" for ring in polygons]
    return "MULTIPOLYGON(" + ", ".join(parts) + ")"


class Area:
    """An outline that can answer 'is this point inside?' quickly."""

    def __init__(self, name: str, polygons: list[Ring], **attrs):
        self.name, self.polygons, self.attrs = name, polygons, attrs
        lons = [x for ring in polygons for x, _ in ring]
        lats = [y for ring in polygons for _, y in ring]
        self.bbox = (min(lons), min(lats), max(lons), max(lats))

    def contains(self, lon: float, lat: float) -> bool:
        w, s, e, n = self.bbox
        if not (w <= lon <= e and s <= lat <= n):
            return False
        inside = False
        for ring in self.polygons:
            for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
                if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
                    inside = not inside
        return inside


def holder(points: list[tuple[float, float]], areas: list[Area]) -> Area | None:
    """The area containing most of the points (an outline's sampled vertices, or one point)."""
    votes = Counter()
    for lon, lat in points:
        for area in areas:
            if area.contains(lon, lat):
                votes[area.name] += 1
                break
    if not votes:
        return None
    best = votes.most_common(1)[0][0]
    return next(a for a in areas if a.name == best)


def sample(polygons: list[Ring]) -> list[tuple[float, float]]:
    vertices = [p for ring in polygons for p in ring[:-1]]
    step = max(1, len(vertices) // SAMPLE_VERTICES)
    return vertices[::step]


def clean_municipality(name: str) -> str:
    return re.sub(r"^(Municipio|Municipalidad)( de)?\s+", "", name.strip())


def write(name: str, rows: list[dict]) -> None:
    with open(SEEDS / name, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda r: r["osm_id"]))


def main() -> int:
    zones = overpass(ZONES_QUERY)
    time.sleep(5)
    districts = overpass(DISTRICTS_QUERY)
    time.sleep(5)
    admin = overpass(AREAS_QUERY)

    departments = [
        Area(el["tags"]["name"], rings(el))
        for el in admin
        if el["tags"]["admin_level"] == "4" and el["tags"]["name"] in DEPARTMENTS and rings(el)
    ]
    municipalities = []
    for el in admin:
        if el["tags"]["admin_level"] != "8":
            continue
        polygons = rings(el)
        if not polygons:
            continue
        department = holder(sample(polygons), departments)
        if department is None:
            continue  # outside Bolivia (border areas of Brazil, Peru, ...)
        municipalities.append(Area(
            clean_municipality(el["tags"]["name"]), polygons,
            osm_id=f"relation/{el['id']}", department=department.name,
        ))

    def place(points: list[tuple[float, float]]) -> dict:
        municipality = holder(points, municipalities)
        department = holder(points, departments)
        return {
            "municipality": municipality.name if municipality else "",
            "department": department.name if department else "",
        }

    zone_rows = []
    for el in zones:
        where = point(el)
        if where is None:
            continue
        zone_rows.append({
            "osm_id": f"{el['type']}/{el['id']}",
            "zone_name": el["tags"]["name"].strip(),
            "place_type": el["tags"]["place"],
            "latitude": round(where[1], 6),
            "longitude": round(where[0], 6),
            **place([where]),
        })

    district_rows = []
    for el in districts:
        polygons = rings(el)
        if not polygons:
            continue
        district_rows.append({
            "osm_id": f"relation/{el['id']}",
            "district_name": el["tags"]["name"].strip(),
            "admin_level": int(el["tags"]["admin_level"]),
            **place(sample(polygons)),
            "outline_wkt": wkt(polygons),
        })

    municipality_rows = [
        {
            "osm_id": m.attrs["osm_id"],
            "municipality_name": m.name,
            "department": m.attrs["department"],
            "outline_wkt": wkt([simplify(ring, SIMPLIFY_DEGREES) for ring in m.polygons]),
        }
        for m in municipalities
    ]

    write("osm_zones.csv", zone_rows)
    write("osm_districts.csv", district_rows)
    write("osm_municipalities.csv", municipality_rows)
    print(f"Zones {len(zone_rows)} ({sum(1 for r in zone_rows if r['municipality'])} placed), "
          f"districts {len(district_rows)} ({sum(1 for r in district_rows if r['municipality'])} placed), "
          f"municipalities {len(municipality_rows)}, departments {len(departments)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
