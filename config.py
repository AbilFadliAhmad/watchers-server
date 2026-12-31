import json
import os

DB_NAME = "watchers.db"
UPLOAD_DIR = "downloads"
os.makedirs(UPLOAD_DIR, exist_ok=True)

TIME_RANGE_MAP = {
    "1w": "-7 days",
    "2w": "-14 days",
    "1m": "-1 month",
    "3m": "-3 months",
    "6m": "-6 months",
    "1y": "-1 year",
}

ACCESS_ITEMS = [
    {"key": "pesan", "label": "Pesan", "icon": "message-square"},
    {"key": "kunci", "label": "Kunci", "icon": "lock"},
    {"key": "kunjungi", "label": "Kunjungi", "icon": "external-link"},
    {"key": "update", "label": "Update", "icon": "refresh-cw"},
    {"key": "matikan", "label": "Matikan", "icon": "power"},
    {"key": "log_aktifitas", "label": "Log Aktifitas", "icon": "activity"},
    {"key": "kesehatan_client", "label": "Kesehatan Client", "icon": "heart-pulse"},
    {"key": "file_explorer", "label": "File Explorer", "icon": "folder"},
    {"key": "edit_nama", "label": "Edit Nama", "icon": "pencil"},
]

DEFAULT_ACCESS: dict[str, bool] = {item["key"]: False for item in ACCESS_ITEMS}
FULL_ACCESS: dict[str, bool] = {item["key"]: True for item in ACCESS_ITEMS}


def _parse_raw_access(raw_access) -> dict:
    if isinstance(raw_access, dict):
        return raw_access
    if isinstance(raw_access, str) and raw_access.strip():
        try:
            parsed = json.loads(raw_access)
            return parsed if isinstance(parsed, dict) else {}
        except (json.JSONDecodeError, TypeError):
            return {}
    return {}


def normalize_access(raw_access) -> dict[str, bool]:
    """Menormalisasi dict/JSON string menjadi tepat 9 key boolean yang valid."""
    parsed = _parse_raw_access(raw_access)
    return {key: bool(parsed.get(key, False)) for key in DEFAULT_ACCESS}


def resolve_role_access(role_name: str | None, role_access_raw) -> dict[str, bool]:
    """Mengembalikan hak akses efektif berdasarkan role (admin selalu penuh)."""
    if (role_name or "").strip().lower() == "admin":
        return FULL_ACCESS.copy()
    return normalize_access(role_access_raw)