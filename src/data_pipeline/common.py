from __future__ import annotations

import math
import os
import unicodedata
from collections.abc import Iterable, Sequence
from pathlib import Path

from src.config import BASE_DIR

RAW_DIR = BASE_DIR / "data" / "raw"
PROCESSED_DIR = BASE_DIR / "data" / "processed"

CITY = "臺中市"
# Display prefix used by the app, resolver aliases and API (kept for compatibility).
APP_CITY = "台中市"

EARTH_RADIUS_KM = 6371.0088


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


def normalize_text(value: object) -> str:
    """NFKC (full-width digits to ASCII), strip, and unify 台 -> 臺 for the city prefix."""
    text = unicodedata.normalize("NFKC", str(value or "")).strip()
    return text.replace("台中市", CITY)


def match_district(address: object, districts: Sequence[str]) -> str | None:
    """Return the district whose name directly follows the city prefix, e.g. 臺中市西屯區... -> 西屯區."""
    text = normalize_text(address)
    if not text.startswith(CITY):
        return None
    rest = text[len(CITY):]
    for district in districts:
        if rest.startswith(district):
            return district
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


def assign_points(lons: Sequence[float], lats: Sequence[float], features: Sequence[dict]) -> list[str | None]:
    """Name of the district polygon containing each point (even-odd rule), or None."""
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
                result[i] = feature["properties"]["district"]
    return result
