import sqlite3
import uuid
from typing import Optional

from config import DB_NAME, TIME_RANGE_MAP


def record_activity_logs(
    client_ids: list[str],
    action_type: str,
    details: str,
    executed_by: str | None = None,
    is_warning: bool | str = False,
):
    """Mencatat aktivitas perintah secara batch ke activity_logs dan pelanggaran ke user_violations."""
    if not client_ids:
        return

    batch_id = str(uuid.uuid4()) if len(client_ids) > 1 else None
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    try:
        activity_records = [
            (client_id, batch_id, action_type, details, executed_by)
            for client_id in client_ids
        ]
        cursor.executemany(
            """
            INSERT INTO activity_logs (client_id, batch_id, action_type, details, executed_by)
            VALUES (?, ?, ?, ?, ?)
            """,
            activity_records,
        )

        is_violation = is_warning in [True, "iya", "true", "True", 1]
        if is_violation:
            violation_records = [
                (client_id, action_type, details, executed_by)
                for client_id in client_ids
            ]
            cursor.executemany(
                """
                INSERT INTO user_violations (client_id, action_type, details, executed_by)
                VALUES (?, ?, ?, ?)
                """,
                violation_records,
            )

        conn.commit()
    except Exception as e:
        print(f"[!] Gagal mencatat batch log aktivitas/pelanggaran: {e}", flush=True)
        conn.rollback()
    finally:
        conn.close()


def get_violation_advice(total_count: int) -> dict:
    """Mengembalikan level, warna badge, saran, dan rekomendasi berdasarkan jumlah pelanggaran."""
    if total_count <= 2:
        return {
            "level": "Ringan",
            "badge_color": "bg-yellow-950 text-yellow-400 border-yellow-800/80",
            "icon": "alert-circle",
            "advice": "Siswa terdeteksi melakukan pelanggaran minor (1–2 kali).",
            "recommendation": "Berikan teguran lisan atau kirim pesan pengingat langsung via sistem.",
        }
    elif 3 <= total_count <= 5:
        return {
            "level": "Sedang",
            "badge_color": "bg-amber-950 text-amber-400 border-amber-800/80",
            "icon": "alert-triangle",
            "advice": "Siswa berulang kali mengabaikan aturan lab (3–5 kali).",
            "recommendation": "Lakukan Kunci Layar (Lock Screen) sementara selama 5-10 menit & panggil siswa ke meja instruktur.",
        }
    else:
        return {
            "level": "Berat / Kritis",
            "badge_color": "bg-rose-950 text-rose-400 border-rose-800/80 animate-pulse",
            "icon": "shield-alert",
            "advice": "Tingkat pelanggaran sangat tinggi (>5 kali). Berpotensi mengganggu ketertiban praktikum.",
            "recommendation": "Kunci Layar selama 1 harian / Skorsing sesi praktikum & laporkan audit log ini ke Direktur/Staf.",
        }


async def get_logs_data(
    current_user: dict,
    action: Optional[str] = None,
    time_range: str = "1w",
    limit: int = 100,
) -> dict:
    """Mengambil data pelanggaran (dikelompokkan per PC) dan log aktivitas umum (dikelompokkan per batch_id)."""
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    try:
        user_room = (current_user.get("room") or "all").lower()
        user_role = (current_user.get("role") or "").lower()
        time_modifier = TIME_RANGE_MAP.get(time_range, "-7 days")

        # 1. Data pelanggaran (user_violations)
        v_where = ["v.created_at >= datetime('now', ?)"]
        v_params = [time_modifier]

        if user_room != "all" and user_role not in ["admin", "developer", "direktur"]:
            v_where.append("LOWER(c.name) LIKE ?")
            v_params.append(f"{user_room}%")

        if action and action.strip():
            v_where.append("v.action_type = ?")
            v_params.append(action.strip())

        cursor.execute(
            f"""
            SELECT
                v.id,
                v.client_id,
                COALESCE(c.name, v.client_id) AS hostname,
                v.action_type,
                v.details,
                COALESCE(u.username, 'System') AS executed_by_username,
                v.created_at
            FROM user_violations v
            LEFT JOIN clients c ON v.client_id = c.id
            LEFT JOIN users u ON v.executed_by = u.id
            WHERE {' AND '.join(v_where)}
            ORDER BY v.id DESC
            """,
            tuple(v_params),
        )
        raw_violations = [dict(row) for row in cursor.fetchall()]

        grouped_violations = {}
        for item in raw_violations:
            cid = item["client_id"]
            if cid not in grouped_violations:
                grouped_violations[cid] = {
                    "client_id": cid,
                    "hostname": item["hostname"],
                    "total_violations": 0,
                    "latest_at": item["created_at"],
                    "records": [],
                }
            grouped_violations[cid]["total_violations"] += 1
            grouped_violations[cid]["records"].append(item)

        violations_summary = sorted(
            grouped_violations.values(),
            key=lambda x: x["total_violations"],
            reverse=True,
        )
        for item in violations_summary:
            item["advice_info"] = get_violation_advice(item["total_violations"])

        # 2. Data log aktivitas umum (activity_logs)
        l_where = ["l.created_at >= datetime('now', ?)"]
        l_params = [time_modifier]

        if user_room != "all" and user_role not in ["admin", "developer", "direktur"]:
            l_where.append("LOWER(c.name) LIKE ?")
            l_params.append(f"{user_room}%")

        if action and action.strip():
            l_where.append("l.action_type = ?")
            l_params.append(action.strip())

        cursor.execute(
            f"""
            SELECT
                MAX(l.id) AS id,
                l.batch_id,
                COUNT(l.id) AS total_targets,
                GROUP_CONCAT(COALESCE(c.name, l.client_id), '||') AS raw_targets,
                l.action_type,
                l.details,
                COALESCE(u.username, 'System') AS executed_by_username,
                MAX(l.created_at) AS created_at
            FROM activity_logs l
            LEFT JOIN clients c ON l.client_id = c.id
            LEFT JOIN users u ON l.executed_by = u.id
            WHERE {' AND '.join(l_where)}
            GROUP BY COALESCE(l.batch_id, 'single_' || l.id)
            ORDER BY MAX(l.id) DESC
            LIMIT ?
            """,
            tuple(l_params + [limit]),
        )
        raw_logs = [dict(row) for row in cursor.fetchall()]

        logs = []
        for row in raw_logs:
            targets = row["raw_targets"].split("||") if row["raw_targets"] else []
            row["targets"] = targets
            row["is_multi"] = len(targets) > 1
            row["hostname"] = (
                targets[0] if len(targets) == 1 else f"Multi ({len(targets)} PC)"
            )
            logs.append(row)

        return {
            "status": "success",
            "violations_summary": violations_summary,
            "logs": logs,
        }
    finally:
        conn.close()