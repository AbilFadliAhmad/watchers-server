import json
import sqlite3
import uuid

import bcrypt

from auth import hash_password
from config import DB_NAME, FULL_ACCESS

def init_db():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    try:
        cursor.execute("PRAGMA foreign_keys = ON;")
        full_access_json = json.dumps(FULL_ACCESS)

        # 1. Tabel rooms
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS rooms (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL
            )
        """)
        cursor.execute("INSERT OR IGNORE INTO rooms (id, name) VALUES (1, 'all')")

        # 2. Tabel roles (menyimpan konfigurasi access JSON)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS roles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                access TEXT DEFAULT '{}'
            )
        """)
        _ensure_column(cursor, "roles", "access", "TEXT DEFAULT '{}'")
        cursor.execute(
            "INSERT OR IGNORE INTO roles (id, name, access) VALUES (1, 'admin', ?)",
            (full_access_json,),
        )
        cursor.execute(
            "UPDATE roles SET access = ? WHERE LOWER(name) = 'admin'",
            (full_access_json,),
        )

        # 3. Tabel users (tanpa kolom access; hak akses mengikuti roles)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role_id INTEGER NOT NULL DEFAULT 1,
                room_id INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY (role_id) REFERENCES roles(id) ON DELETE RESTRICT ON UPDATE CASCADE,
                FOREIGN KEY (room_id) REFERENCES rooms(id) ON DELETE RESTRICT ON UPDATE CASCADE
            )
        """)
        _drop_column_if_exists(cursor, "users", "access")

        # 4. Tabel stream_settings
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS stream_settings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                mode TEXT UNIQUE NOT NULL CHECK(mode IN ('grid', 'fullscreen')),
                quality INTEGER NOT NULL,
                scale_width INTEGER NOT NULL,
                scale_height INTEGER NOT NULL,
                interval REAL NOT NULL
            )
        """)

        # 5. Tabel clients
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS clients (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                is_locked INTEGER DEFAULT 0,
                message TEXT DEFAULT '',
                password TEXT DEFAULT ''
            )
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_clients_hostname ON clients(name)")

        # 6. Tabel client_diagnostics
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS client_diagnostics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                client_id TEXT NOT NULL UNIQUE,
                health_status TEXT DEFAULT 'Tidak Diketahui',
                health_json TEXT DEFAULT '{}',
                storage_json TEXT DEFAULT '[]',
                apps_json TEXT DEFAULT '[]',
                apps_count INTEGER DEFAULT 0,
                updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (client_id) REFERENCES clients(id) ON DELETE CASCADE
            )
        """)
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_client_diagnostics_client_id ON client_diagnostics(client_id)"
        )

        # 7. Tabel agent_installers
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS agent_installers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                version TEXT NOT NULL,
                url TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 8. Tabel active_ota_config
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS active_ota_config (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                name TEXT NOT NULL,
                version TEXT NOT NULL,
                url TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 9. Akun Default (role_id=1 'admin' & room_id=1 'all')
        cursor.execute("SELECT COUNT(*) FROM users")
        if cursor.fetchone()[0] == 0:
            cursor.execute(
                """
                INSERT INTO users (id, username, password_hash, role_id, room_id)
                VALUES (?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), "direktur", hash_password("123"), 1, 1),
            )

        # 10. Data Stream Settings Default
        default_settings = [
            ("grid", 50, 640, 360, 5.0),
            ("fullscreen", 70, 1280, 720, 1.0),
        ]
        cursor.executemany(
            """
            INSERT OR IGNORE INTO stream_settings (mode, quality, scale_width, scale_height, interval)
            VALUES (?, ?, ?, ?, ?)
            """,
            default_settings,
        )

        # 11. Tabel activity_logs
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS activity_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                client_id TEXT NOT NULL,
                batch_id TEXT DEFAULT NULL,
                action_type TEXT NOT NULL CHECK(action_type IN ('message', 'lock', 'unlock', 'open_url', 'macro', 'shutdown', 'ota_update')),
                details TEXT DEFAULT '',
                executed_by TEXT DEFAULT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (client_id) REFERENCES clients(id) ON DELETE CASCADE,
                FOREIGN KEY (executed_by) REFERENCES users(id) ON DELETE SET NULL
            )
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_logs_client_id ON activity_logs(client_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_logs_executed_by ON activity_logs(executed_by)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_logs_created_at ON activity_logs(created_at)")

        # 12. Tabel user_violations
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS user_violations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                client_id TEXT NOT NULL,
                batch_id TEXT DEFAULT NULL,
                action_type TEXT NOT NULL,
                details TEXT DEFAULT '',
                executed_by TEXT DEFAULT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (client_id) REFERENCES clients(id) ON DELETE CASCADE,
                FOREIGN KEY (executed_by) REFERENCES users(id) ON DELETE SET NULL
            )
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_violations_client_id ON user_violations(client_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_violations_executed_by ON user_violations(executed_by)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_violations_created_at ON user_violations(created_at)")

        # 13. Tabel client_password
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS client_password (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                password TEXT NOT NULL
            )
        """)
        cursor.execute("SELECT 1 FROM client_password WHERE id = 1;")
        if cursor.fetchone() is None:
            hashed_password = bcrypt.hashpw(b"admin123", bcrypt.gensalt()).decode("utf-8")
            cursor.execute(
                "INSERT OR IGNORE INTO client_password (id, password) VALUES (?, ?)",
                (1, hashed_password),
            )

        # 14. Tabel chat_messages
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                client_id TEXT NOT NULL,
                sender_role TEXT NOT NULL,
                sender_name TEXT NOT NULL,
                message TEXT NOT NULL,
                is_read INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (client_id) REFERENCES clients(id) ON DELETE CASCADE
            )
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_chat_client_created
            ON chat_messages (client_id, id DESC)
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_chat_unread
            ON chat_messages (client_id, sender_role)
            WHERE is_read = 0
        """)

        conn.commit()
    finally:
        conn.close()