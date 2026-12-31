import os
import re
import sqlite3

import httpx
from dotenv import load_dotenv

from config import DB_NAME, FULL_ACCESS, normalize_access, resolve_role_access

load_dotenv()

WATCHER_FILENAME_REGEX = re.compile(
    r"^WatchersAgent-v\d+\.\d+\.\d+-(x64|x86|arm64)\.exe$", re.IGNORECASE
)


async def get_management_data(user_role: str, room: str | None = None) -> dict:
    """Mengambil data manajemen khusus admin (access bersumber dari roles), serta clients & groups untuk semua role."""
    is_admin = (user_role or "").strip().lower() == "admin"
    clean_room = (room or "").strip()
    is_all_room = not clean_room or clean_room.lower() == "all"

    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    try:
        if is_all_room:
            cursor.execute("SELECT * FROM clients ORDER BY name ASC")
        else:
            cursor.execute(
                """
                SELECT * FROM clients
                WHERE LOWER(name) = LOWER(?)
                   OR LOWER(name) LIKE LOWER(?)
                ORDER BY name ASC
                """,
                (clean_room, f"{clean_room}-%"),
            )
        clients = [dict(row) for row in cursor.fetchall()]

        seen_groups = {"all"}
        groups = ["all"]
        for client in clients:
            raw_name = (client.get("name") or "").strip()
            if raw_name:
                prefix = raw_name.split("-")[0].strip()
                if prefix and prefix.lower() not in seen_groups:
                    seen_groups.add(prefix.lower())
                    groups.append(prefix)

        if not is_admin:
            return {
                "rooms": [],
                "roles": [],
                "users": [],
                "clients": clients,
                "groups": groups,
                "installers": [],
            }

        cursor.execute("SELECT id, name FROM rooms ORDER BY id ASC")
        rooms = [dict(row) for row in cursor.fetchall()]

        cursor.execute("SELECT id, name, access FROM roles ORDER BY id ASC")
        roles = []
        for row in cursor.fetchall():
            role_item = dict(row)
            role_item["access"] = (
                FULL_ACCESS.copy()
                if role_item["name"].lower() == "admin"
                else normalize_access(role_item.get("access"))
            )
            roles.append(role_item)

        cursor.execute("""
            SELECT
                u.id,
                u.username,
                r.name AS role,
                r.access AS role_access,
                rm.name AS room
            FROM users u
            INNER JOIN roles r ON u.role_id = r.id
            INNER JOIN rooms rm ON u.room_id = rm.id
            ORDER BY u.id ASC
        """)
        users = []
        for row in cursor.fetchall():
            user_item = dict(row)
            role_access = user_item.pop("role_access", None)
            user_item["access"] = resolve_role_access(user_item.get("role"), role_access)
            users.append(user_item)

        cursor.execute(
            "SELECT name, version, url, sha256 FROM agent_installers ORDER BY id DESC"
        )
        installer_rows = cursor.fetchall()
        installers = [
            dict(row)
            for row in installer_rows
            if WATCHER_FILENAME_REGEX.match(row["name"])
        ]

        return {
            "rooms": rooms,
            "roles": roles,
            "users": users,
            "clients": clients,
            "groups": groups,
            "installers": installers,
        }
    finally:
        conn.close()


def fetch_stream_config_from_db() -> dict:
    """Mengambil konfigurasi streaming dari SQLite untuk dimuat ke RAM."""
    config = {}
    conn = None
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute(
            "SELECT mode, quality, scale_width, scale_height, interval FROM stream_settings"
        )
        rows = cursor.fetchall()

        for mode, quality, scale_width, scale_height, interval in rows:
            config[mode] = {
                "quality": quality,
                "scale": [int(scale_width), int(scale_height)],
                "interval": interval,
            }
    except Exception as e:
        print(f"[!] Gagal membaca stream_settings dari DB: {e}")
        config = {
            "grid": {"quality": 50, "scale": [640, 360], "interval": 5.0},
            "fullscreen": {"quality": 70, "scale": [1280, 720], "interval": 0.066},
        }
    finally:
        if conn:
            conn.close()
    return config


async def fetch_domain_devices(domain: str) -> dict:
    """Mengambil data lisensi & daftar device_id dari Hub lalu mencocokkannya dengan tabel clients."""
    default_data = {
        "bound": False,
        "credential_key": "",
        "tier": "",
        "max_devices": 0,
        "expired_at": "",
        "device_ids": [],
        "devices": [],
    }
    if not domain:
        return default_data

    hub_base_url = "https://watchers-hub-five.vercel.app"
    hub_internal_secret = os.environ.get("HUB_INTERNAL_SECRET", "").strip()

    headers = {"Content-Type": "application/json"}
    if hub_internal_secret:
        headers["X-Hub-Internal-Secret"] = hub_internal_secret

    result_data = default_data.copy()

    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(
                f"{hub_base_url}/api/domain-devices",
                json={"domain": domain},
                headers=headers,
            )
            if resp.status_code == 200:
                payload = resp.json()
                result_data["bound"] = bool(payload.get("bound", False))
                result_data["credential_key"] = payload.get("credential_key", "")
                result_data["tier"] = payload.get("tier", "")
                result_data["max_devices"] = int(payload.get("max_devices", 0))
                result_data["expired_at"] = payload.get("expired_at", "")
                result_data["device_ids"] = payload.get("device_ids", [])
    except Exception as e:
        print(
            f"[!] Gagal mengambil /api/domain-devices untuk domain '{domain}': {e}",
            flush=True,
        )
        return result_data

    device_ids = result_data["device_ids"]
    if not device_ids:
        return result_data

    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    try:
        placeholders = ",".join("?" for _ in device_ids)
        cursor.execute(
            f"SELECT id, name, is_locked, message FROM clients WHERE id IN ({placeholders})",
            tuple(device_ids),
        )
        client_map = {row["id"]: dict(row) for row in cursor.fetchall()}

        devices = []
        for dev_id in device_ids:
            client_info = client_map.get(dev_id)
            client_name = (client_info.get("name") or "").strip() if client_info else ""
            devices.append({
                "device_id": dev_id,
                "name": client_name if client_name else "unknown",
                "is_locked": int(client_info.get("is_locked", 0)) if client_info else 0,
                "message": client_info.get("message", "") if client_info else "",
                "registered_locally": client_info is not None,
            })

        result_data["devices"] = devices
    finally:
        cursor.close()
        conn.close()

    return result_data