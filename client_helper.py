import json
import re
import sqlite3
from datetime import datetime

from config import DB_NAME


def get_all_diagnostics() -> list[dict]:
    """Mengambil seluruh kolom client_diagnostics dan nama dari tabel clients."""
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    devices = []

    try:
        cursor.execute("""
            SELECT d.*, c.name AS name
            FROM client_diagnostics d
            LEFT JOIN clients c ON d.client_id = c.id
            ORDER BY c.name ASC
        """)
        rows = cursor.fetchall()
        print(f"[+] get_all_diagnostics: {len(rows)} records fetched.", flush=True)

        for row in rows:
            item = dict(row)
            item["name"] = item.get("name") or item["client_id"]

            try:
                item["health"] = (
                    json.loads(item["health_json"]) if item.get("health_json") else None
                )
            except (json.JSONDecodeError, TypeError):
                item["health"] = None

            try:
                item["storage"] = (
                    json.loads(item["storage_json"]) if item.get("storage_json") else []
                )
            except (json.JSONDecodeError, TypeError):
                item["storage"] = []

            try:
                item["apps"] = (
                    json.loads(item["apps_json"]) if item.get("apps_json") else []
                )
            except (json.JSONDecodeError, TypeError):
                item["apps"] = []

            item.pop("health_json", None)
            item.pop("storage_json", None)
            item.pop("apps_json", None)

            devices.append(item)
    except Exception as e:
        print(f"[!] Error get_all_diagnostics: {e}", flush=True)
    finally:
        conn.close()

    return devices


def upsert_client_and_diagnostics(
    device_id: str, hostname: str, diagnostics: dict | None = None
) -> dict:
    """Insert client baru jika belum ada dan upsert data diagnostiknya."""
    conn = sqlite3.connect(DB_NAME)
    conn.execute("PRAGMA foreign_keys = ON;")
    cursor = conn.cursor()
    try:
        cursor.execute(
            """
            INSERT INTO clients (id, name, is_locked, message, password)
            VALUES (?, ?, 0, '', '')
            ON CONFLICT(id) DO NOTHING
            """,
            (device_id, hostname),
        )

        if isinstance(diagnostics, dict):
            health = diagnostics.get("health") or {}
            storage = diagnostics.get("storage") or []
            apps = diagnostics.get("apps")

            health_status = (
                health.get("status", "Sehat") if isinstance(health, dict) else "Sehat"
            )
            health_json = json.dumps(health, ensure_ascii=False)
            storage_json = json.dumps(storage, ensure_ascii=False)

            has_apps = isinstance(apps, list)
            apps_json = json.dumps(apps, ensure_ascii=False) if has_apps else None
            apps_count = len(apps) if has_apps else 0
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            cursor.execute(
                """
                INSERT INTO client_diagnostics (
                    client_id, health_status, health_json, storage_json, apps_json, apps_count, updated_at
                )
                VALUES (?, ?, ?, ?, COALESCE(?, '[]'), ?, ?)
                ON CONFLICT(client_id) DO UPDATE SET
                    health_status = excluded.health_status,
                    health_json = excluded.health_json,
                    storage_json = excluded.storage_json,
                    apps_json = CASE
                        WHEN ? IS NOT NULL THEN excluded.apps_json
                        ELSE client_diagnostics.apps_json
                    END,
                    apps_count = CASE
                        WHEN ? IS NOT NULL THEN excluded.apps_count
                        ELSE client_diagnostics.apps_count
                    END,
                    updated_at = excluded.updated_at
                """,
                (
                    device_id,
                    health_status,
                    health_json,
                    storage_json,
                    apps_json,
                    apps_count,
                    now_str,
                    apps_json,
                    apps_json,
                ),
            )

        conn.commit()

        cursor.execute(
            "SELECT is_locked, message, password, name FROM clients WHERE id = ?",
            (device_id,),
        )
        row = cursor.fetchone()
        if row:
            return {
                "is_locked": bool(row[0]),
                "message": row[1] or "DIKUNCI OLEH GURU",
                "password": row[2] or "",
                "name": row[3] or hostname,
            }
    except Exception as e:
        print(f"[!] Error upsert_client_and_diagnostics: {e}", flush=True)
    finally:
        conn.close()

    return {"is_locked": False, "message": "", "password": "", "name": hostname}


def update_clients_lock_status(
    device_ids: list[str], is_locked: bool, message: str = "", password: str = ""
):
    if not device_ids:
        return

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    try:
        records = [
            (1 if is_locked else 0, message, password, dev_id)
            for dev_id in device_ids
        ]
        cursor.executemany(
            """
            UPDATE clients
            SET is_locked = ?, message = ?, password = ?
            WHERE id = ?
            """,
            records,
        )
        conn.commit()
    except Exception as e:
        print(f"[!] Error update_clients_lock_status: {e}", flush=True)
        conn.rollback()
    finally:
        conn.close()


async def verify_client_password(
    input_password: str, device_id: str, sid: str, sio
) -> dict:
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    try:
        cursor.execute(
            "SELECT password, is_locked FROM clients WHERE id = ?", (device_id,)
        )
        row = cursor.fetchone()

        if not row:
            return {
                "success": False,
                "message": "Perangkat tidak terdaftar di database server.",
            }

        db_password = row[0] or ""
        if input_password == db_password:
            update_clients_lock_status([device_id], is_locked=False)
            await sio.emit("command", {"action": "unlock"}, to=sid)
            return {"success": True, "message": "Kata sandi cocok."}

        return {"success": False, "message": "Kata sandi salah!"}
    except Exception as e:
        print(f"[!] Error pada verify_unlock_password: {e}", flush=True)
        return {"success": False, "message": "Terjadi kesalahan internal server."}
    finally:
        conn.close()


async def save_installer_meta(name: str, version: str, url: str, sha256: str):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    try:
        cursor.execute(
            """
            INSERT INTO agent_installers (name, version, url, sha256)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET
                version = excluded.version,
                url = excluded.url,
                sha256 = excluded.sha256,
                created_at = CURRENT_TIMESTAMP
            """,
            (name, version, url, sha256),
        )
        conn.commit()
    finally:
        conn.close()


async def delete_installer_meta(name: str) -> bool:
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    try:
        cursor.execute("DELETE FROM agent_installers WHERE name = ?", (name,))
        rows_affected = cursor.rowcount
        conn.commit()
        return rows_affected > 0
    finally:
        conn.close()


def set_active_installer_config(name: str, version: str, url: str, sha256: str):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    try:
        cursor.execute(
            """
            INSERT INTO active_ota_config (id, name, version, url, sha256, updated_at)
            VALUES (1, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                version = excluded.version,
                url = excluded.url,
                sha256 = excluded.sha256,
                updated_at = CURRENT_TIMESTAMP
            """,
            (name, version, url, sha256),
        )
        conn.commit()
    finally:
        conn.close()


def get_active_installer_config():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    try:
        cursor.execute(
            "SELECT name, version, url, sha256, updated_at FROM active_ota_config WHERE id = 1"
        )
        row = cursor.fetchone()
    finally:
        conn.close()

    import main

    main.CURRENT_VERSION = row["version"] if row else "0.0.0"
    main.CURRENT_SHA256 = row["sha256"] if row else ""
    main.CURRENT_URL_DOWNLOAD = row["url"] if row else ""

    return dict(row) if row else None


def parse_version(version_str: str) -> tuple:
    try:
        clean_str = version_str.lower().replace("v", "").strip()
        return tuple(map(int, clean_str.split(".")))
    except Exception:
        return (0, 0, 0)


def parse_version_from_filename(filename: str) -> str:
    match = re.search(r"v?(\d+\.\d+\.\d+)", filename)
    return match.group(1) if match else "1.0.0"


# --- HELPER CHATTING (Dipindahkan dari main.py) ---
def save_chat_message(
    client_id: str,
    sender_role: str,
    sender_name: str,
    message: str,
    is_read: int = 0,
) -> dict:
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    try:
        cursor.execute(
            """
            INSERT INTO chat_messages (client_id, sender_role, sender_name, message, is_read)
            VALUES (?, ?, ?, ?, ?)
            """,
            (client_id, sender_role, sender_name, message, is_read),
        )
        msg_id = cursor.lastrowid
        conn.commit()

        cursor.execute("SELECT * FROM chat_messages WHERE id = ?", (msg_id,))
        row = cursor.fetchone()
        return dict(row) if row else {}
    finally:
        cursor.close()
        conn.close()


def mark_admin_messages_read(client_id: str) -> int:
    """Menandai seluruh pesan dari admin sebagai sudah dibaca siswa."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    try:
        cursor.execute(
            """
            UPDATE chat_messages
            SET is_read = 1
            WHERE client_id = ? AND sender_role = 'admin' AND is_read = 0
            """,
            (client_id,),
        )
        conn.commit()
        return cursor.rowcount
    finally:
        cursor.close()
        conn.close()


def get_chat_history_by_client(
    client_id: str, limit: int = 50, mark_read_by_admin: bool = False
) -> list[dict]:
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    try:
        if mark_read_by_admin:
            cursor.execute(
                """
                UPDATE chat_messages
                SET is_read = 1
                WHERE client_id = ? AND sender_role = 'student' AND is_read = 0
                """,
                (client_id,),
            )
            conn.commit()

        cursor.execute(
            """
            SELECT id, client_id, sender_role, sender_name, message, is_read, created_at
            FROM chat_messages
            WHERE client_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (client_id, limit),
        )
        rows = [dict(r) for r in cursor.fetchall()]
        rows.reverse()
        return rows
    finally:
        cursor.close()
        conn.close()


def get_chat_overview() -> list[dict]:
    """Mengambil 1 pesan terakhir per client_id beserta status is_read."""
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    try:
        cursor.execute("""
            WITH latest_msg AS (
                SELECT
                    id,
                    client_id,
                    sender_role,
                    sender_name,
                    message,
                    is_read,
                    created_at,
                    ROW_NUMBER() OVER (
                        PARTITION BY client_id
                        ORDER BY id DESC
                    ) AS rn
                FROM chat_messages
            )
            SELECT
                client_id,
                id AS last_id,
                sender_role,
                sender_name,
                message,
                is_read,
                created_at
            FROM latest_msg
            WHERE rn = 1
            ORDER BY id DESC
        """)
        return [dict(r) for r in cursor.fetchall()]
    finally:
        cursor.close()
        conn.close()