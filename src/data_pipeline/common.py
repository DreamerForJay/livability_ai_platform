from __future__ import annotations

import math
import unicodedata
from collections.abc import Iterable, Sequence

from src.config import BASE_DIR

RAW_DIR = BASE_DIR / "data" / "raw"
PROCESSED_DIR = BASE_DIR / "data" / "processed"

CITY = "臺中市"
# Display prefix used by the app, resolver aliases and API (kept for compatibility).
APP_CITY = "台中市"

EARTH_RADIUS_KM = 6371.0088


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
