from __future__ import annotations

import json
import math
import os
import re
import unicodedata
from collections.abc import Iterable, Sequence
from pathlib import Path

from src.config import BASE_DIR

RAW_DIR = BASE_DIR / "data" / "raw"
PROCESSED_DIR = BASE_DIR / "data" / "processed"
# Unsimplified nationwide boundaries, gzipped (F-06); properties: town_code, county, district.
RAW_GEOJSON = "districts.geojson.gz"

# The 22 counties/cities as spelled in the MOI boundary data (TOWN_MOI COUNTYNAME).
COUNTIES = (
    "臺北市", "新北市", "桃園市", "臺中市", "臺南市", "高雄市", "基隆市", "新竹市", "嘉義市",
    "新竹縣", "苗栗縣", "彰化縣", "南投縣", "雲林縣", "嘉義縣", "屏東縣", "宜蘭縣", "花蓮縣",
    "臺東縣", "澎湖縣", "金門縣", "連江縣",
)
_TAI_VARIANTS = {county.replace("臺", "台"): county for county in COUNTIES if "臺" in county}

EARTH_RADIUS_KM = 6371.0088


def read_raw_geojson(raw_dir: Path = RAW_DIR) -> dict:
    import gzip

    return json.loads(gzip.decompress((raw_dir / RAW_GEOJSON).read_bytes()).decode("utf-8"))


def load_env(path: Path = BASE_DIR / ".env") -> None:
    """Load KEY=VALUE lines from .env into os.environ without overriding existing variables."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def require_env(name: str) -> str:
    load_env()
    value = os.environ.get(name, "")
    if not value:
        raise SystemExit(f"Missing {name}: put it in the project-root .env (see docs/06_資料來源與計算方式.md).")
    return value


def display_county(county: str) -> str:
    """The app spells county names with 台 (台中市), as the Taichung-only version did."""
    return county.replace("臺", "台")


def normalize_text(value: object) -> str:
    """NFKC (full-width digits to ASCII), strip, and unify 台 -> 臺 in county names."""
    text = unicodedata.normalize("NFKC", str(value or "")).strip()
    for variant, county in _TAI_VARIANTS.items():
        text = text.replace(variant, county)
    return text


TownIndex = dict[str, list[tuple[str, str]]]


def town_index(towns: Iterable[tuple[str, str, str]]) -> TownIndex:
    """county -> [(district, town_code)], longest district name first so 東勢區 wins over 東區."""
    index: TownIndex = {}
    for county, district, code in towns:
        index.setdefault(county, []).append((district, code))
    for entries in index.values():
        entries.sort(key=lambda entry: -len(entry[0]))
    return index


def match_town(address: object, index: TownIndex) -> str | None:
    """Town code of the county + district at the start of an address, e.g. 臺中市西屯區... -> 66000060.

    A leading postal code (e.g. 407臺中市...) is ignored. Addresses under pre-2010 county names
    (臺中縣、臺北縣...) do not match any current county and are dropped.
    """
    text = re.sub(r"^\d+", "", normalize_text(address))
    for county, entries in index.items():
        if text.startswith(county):
            rest = text[len(county):]
            for district, code in entries:
                if rest.startswith(district):
                    return code
            return None
    return None


def ring_area_centroid(ring: Iterable[Sequence[float]], lat0: float) -> tuple[float, float, float]:
    """Signed area (km^2) and centroid (lon, lat) of a lon/lat ring.

    Uses a local equirectangular projection around ``lat0``; error is well under 1% for a
    district-sized polygon. Clockwise rings (shapefile outer rings) give a negative area.
    """
    kx = math.radians(1) * EARTH_RADIUS_KM * math.cos(math.radians(lat0))
    ky = math.radians(1) * EARTH_RADIUS_KM
    points = [(lon * kx, lat * ky) for lon, lat in ring]
    area2 = cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
        cross = x1 * y2 - x2 * y1
        area2 += cross
        cx += (x1 + x2) * cross
        cy += (y1 + y2) * cross
    if area2 == 0:
        return 0.0, 0.0, 0.0
    area = area2 / 2
    return area, cx / (6 * area) / kx, cy / (6 * area) / ky


def polygon_area_centroid(rings: Sequence[Sequence[Sequence[float]]]) -> tuple[float, float, float]:
    """Area (km^2) and area-weighted centroid (lon, lat) of a shapefile polygon (outer CW, holes CCW)."""
    lats = [lat for ring in rings for _, lat in ring]
    lat0 = (min(lats) + max(lats)) / 2
    total = sx = sy = 0.0
    for ring in rings:
        area, lon, lat = ring_area_centroid(ring, lat0)
        total += area
        sx += lon * area
        sy += lat * area
    return abs(total), sx / total, sy / total


def district_centre(rings: Sequence[Sequence[Sequence[float]]]) -> tuple[float, float, float]:
    """Area (km^2) and a centre point (lon, lat) that lies inside the district.

    Normally the area-weighted centroid. When that falls outside every polygon, e.g. 高雄市旗津區,
    whose remote islands (東沙、太平島) pull the centroid into the sea, use the centroid of the
    largest polygon instead.
    """
    area, lon, lat = polygon_area_centroid(rings)
    polygons = rings_to_multipolygon(rings)
    feature = {"properties": {"town_code": "x"}, "geometry": {"coordinates": polygons}}
    if assign_points([lon], [lat], [feature]) == ["x"]:
        return area, lon, lat

    def polygon_area(polygon: list) -> float:
        outer, *holes = polygon
        return polygon_area_centroid([outer[::-1]] + [hole[::-1] for hole in holes])[0]

    largest = max(polygons, key=polygon_area)
    _, lon, lat = polygon_area_centroid([largest[0][::-1]] + [hole[::-1] for hole in largest[1:]])
    return area, lon, lat


def rings_to_multipolygon(rings: Sequence[Sequence[Sequence[float]]], digits: int = 6) -> list:
    """Group shapefile rings into GeoJSON MultiPolygon coordinates.

    Shapefile outer rings are clockwise and holes counter-clockwise; a hole is attached to the
    outer ring before it. Output follows RFC 7946 (exterior counter-clockwise).
    """
    polygons: list[list] = []
    for ring in rings:
        coords = [[round(lon, digits), round(lat, digits)] for lon, lat in ring]
        signed, _, _ = ring_area_centroid(ring, ring[0][1])
        if signed < 0 or not polygons:  # clockwise -> new outer ring
            polygons.append([coords[::-1]])
        else:
            polygons[-1].append(coords[::-1])
    return polygons


def assign_points(
    lons: Sequence[float], lats: Sequence[float], features: Sequence[dict], key: str = "town_code"
) -> list[str | None]:
    """``properties[key]`` of the polygon containing each point (even-odd rule), or None.

    Use the town code, not the district name: names repeat across counties (東區、大安區...).
    """
    import numpy as np

    px, py = np.asarray(lons, dtype=float), np.asarray(lats, dtype=float)
    result: list[str | None] = [None] * len(px)
    for feature in features:
        rings = [np.asarray(ring) for polygon in feature["geometry"]["coordinates"] for ring in polygon]
        allpts = np.vstack(rings)
        (xmin, ymin), (xmax, ymax) = allpts.min(axis=0), allpts.max(axis=0)
        candidates = np.flatnonzero((px >= xmin) & (px <= xmax) & (py >= ymin) & (py <= ymax))
        if not len(candidates):
            continue
        x1 = np.concatenate([r[:-1, 0] for r in rings])
        y1 = np.concatenate([r[:-1, 1] for r in rings])
        x2 = np.concatenate([r[1:, 0] for r in rings])
        y2 = np.concatenate([r[1:, 1] for r in rings])
        for start in range(0, len(candidates), 256):
            idx = candidates[start:start + 256]
            x, y = px[idx, None], py[idx, None]
            straddles = (y1 > y) != (y2 > y)
            with np.errstate(divide="ignore", invalid="ignore"):
                cross_x = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            inside = (straddles & (x < cross_x)).sum(axis=1) % 2 == 1
            for i in idx[inside]:
                result[i] = feature["properties"][key]
    return result


def simplify_ring(ring: Sequence[Sequence[float]], tolerance: float) -> list[list[float]]:
    """Douglas-Peucker simplification of a closed ring (first point == last point), in degrees."""
    points = [list(p) for p in ring]
    if len(points) <= 4:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    # split the closed ring at its farthest point from the start, so both halves have distinct ends
    x0, y0 = points[0]
    far = max(range(1, len(points) - 1), key=lambda i: (points[i][0] - x0) ** 2 + (points[i][1] - y0) ** 2)
    keep[far] = True
    stack = [(0, far), (far, len(points) - 1)]
    while stack:
        start, end = stack.pop()
        (ax, ay), (bx, by) = points[start], points[end]
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy)
        best, best_index = 0.0, -1
        for i in range(start + 1, end):
            px, py = points[i]
            if length == 0:
                distance = math.hypot(px - ax, py - ay)
            else:
                distance = abs(dy * px - dx * py + bx * ay - by * ax) / length
            if distance > best:
                best, best_index = distance, i
        if best > tolerance:
            keep[best_index] = True
            stack.extend([(start, best_index), (best_index, end)])
    return [p for p, k in zip(points, keep) if k]


def simplify_geojson(geojson: dict, tolerance: float, digits: int = 5) -> dict:
    """Simplify every ring; rings that collapse below 4 points (tiny islands, slivers) are dropped."""
    features = []
    for feature in geojson["features"]:
        polygons = []
        for polygon in feature["geometry"]["coordinates"]:
            rings = [[[round(x, digits), round(y, digits)] for x, y in simplify_ring(ring, tolerance)] for ring in polygon]
            if len(rings[0]) < 4:  # the exterior collapsed: drop the whole polygon with its holes
                continue
            polygons.append([rings[0]] + [hole for hole in rings[1:] if len(hole) >= 4])
        features.append({**feature, "geometry": {"type": "MultiPolygon", "coordinates": polygons}})
    return {"type": "FeatureCollection", "features": features}
