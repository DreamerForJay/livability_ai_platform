import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_PATH = BASE_DIR / "data" / "processed" / "regions.csv"
DATA_META_PATH = BASE_DIR / "data" / "processed" / "regions_meta.json"
GEOJSON_PATH = BASE_DIR / "data" / "processed" / "districts.geojson"

# The app opens on Taichung; API calls without a county also use it (F-06).
DEFAULT_COUNTY = "台中市"
# Display order of the 22 counties (north to south, then the east and the islands).
COUNTY_ORDER = (
    "台北市", "新北市", "基隆市", "桃園市", "新竹市", "新竹縣", "苗栗縣", "台中市", "彰化縣", "南投縣", "雲林縣",
    "嘉義市", "嘉義縣", "台南市", "高雄市", "屏東縣", "宜蘭縣", "花蓮縣", "台東縣", "澎湖縣", "金門縣", "連江縣",
)

DEFAULT_WEIGHTS = {
    "air_quality_score": 0.25,
    "facility_score": 0.25,
    "transport_score": 0.20,
    "public_service_score": 0.15,
    "risk_score": 0.15,
}


def get_env(name: str, default: str | None = None) -> str | None:
    return os.getenv(name, default)


def get_bool_env(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


GEOCODING_PROVIDER = get_env("GEOCODING_PROVIDER", "local")
GEOCODING_USER_AGENT = get_env(
    "GEOCODING_USER_AGENT",
    "livability-ai-platform/1.0 (contact: your-email@example.com)",
)
API_DOCS_ENABLED = get_bool_env("API_DOCS_ENABLED", True)
