import asyncio
import time

import socketio
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from auth import router as auth_router
from client_helper import (
    get_active_installer_config,
    get_all_diagnostics,
    get_chat_history_by_client,
    get_chat_overview,
    mark_admin_messages_read,
    save_chat_message,
    update_clients_lock_status,
    upsert_client_and_diagnostics,
    verify_client_password,
)
from config import UPLOAD_DIR
from init_db import init_db
from routes import api_router, pages_router, upload_router
from services.dashboard_service import fetch_stream_config_from_db
from services.log_service import record_activity_logs
from verify_uninstall import router as uninstall_router

# Init DB & Migrasi kolom otomatis
init_db()

# Variabel global versi agent terbaru
CURRENT_VERSION = "0.0.0"
CURRENT_SHA256 = ""
CURRENT_URL_DOWNLOAD = ""

# Inisialisasi Socket.IO AsyncServer
sio = socketio.AsyncServer(
    async_mode="asgi", cors_allowed_origins="*", max_http_buffer_size=10000000
)

# Inisialisasi FastAPI App
app = FastAPI(title="Watchers Server")
app.include_router(auth_router)
app.include_router(uninstall_router)
app.include_router(api_router)
app.include_router(pages_router)
app.include_router(upload_router)

app.mount("/downloads", StaticFiles(directory=UPLOAD_DIR), name="downloads")
app.mount("/static", StaticFiles(directory="static"), name="static")

STREAM_CONFIG = fetch_stream_config_from_db()
print(f"[*] STREAM_CONFIG dimuat dari DB: {STREAM_CONFIG}")

# In-memory State Management
connected_students: dict[str, dict] = {}
active_admin_chat_rooms: dict[str, str] = {}
teacher_sids: set[str] = set()
active_focus_viewers: dict[str, set[str]] = {}
_diag_timers: dict[str, float] = {}

get_active_installer_config()


async def broadcast_stream_config():
    """Reload config dari DB ke RAM dan broadcast ke seluruh client."""
    global STREAM_CONFIG
    STREAM_CONFIG = fetch_stream_config_from_db()
    await sio.emit("update_config", STREAM_CONFIG)
    print(f"[*] STREAM_CONFIG dibroadcast ulang: {STREAM_CONFIG}")


# --- SOCKET.IO EVENT HANDLERS ---
@sio.event
async def connect(sid, environ):
    print(f"[+] Client tersambung: {sid}")


@sio.event
async def disconnect(sid):
    active_admin_chat_rooms.pop(sid, None)

    found_device_id = None
    for device_id, student_info in connected_students.items():
        if student_info.get("sid") == sid:
            found_device_id = device_id
            break

    if found_device_id:
        student = connected_students.pop(found_device_id)
        print(f"[-] Siswa terputus: {student.get('name')}")
        await sio.emit("student_disconnected", student, room="all")

    elif sid in teacher_sids:
        to_remove = []
        for target_sid, viewers in active_focus_viewers.items():
            if sid in viewers:
                viewers.remove(sid)
                if len(viewers) == 0:
                    to_remove.append(target_sid)
                    await sio.emit(
                        "command",
                        {"action": "set_mode", "mode": "grid"},
                        to=target_sid,
                    )

        for target_sid in to_remove:
            del active_focus_viewers[target_sid]

        teacher_sids.discard(sid)
        print(f"[-] Guru terputus: {sid}")


@sio.on("start_focus_view")  # type: ignore
async def on_start_focus(sid, data):
    device_id = (data or {}).get("device_id")
    target_sid = connected_students.get(device_id, {}).get("sid")
    if not device_id or not target_sid:
        return

    active_focus_viewers.setdefault(target_sid, set()).add(sid)
    await sio.emit("command", {"action": "set_mode", "mode": "focus"}, to=target_sid)


@sio.on("stop_focus_view")  # type: ignore
async def on_stop_focus(sid, data):
    target_sid = (data or {}).get("target_sid")
    if target_sid and target_sid in active_focus_viewers:
        active_focus_viewers[target_sid].discard(sid)
        if len(active_focus_viewers[target_sid]) == 0:
            del active_focus_viewers[target_sid]
            await sio.emit("command", {"action": "set_mode", "mode": "grid"}, to=target_sid)


@sio.on("register_teacher")  # type: ignore
async def on_register_teacher(sid, data):
    user_data = (data or {}).get("user") or {}
    room_name = user_data.get("room")
    role = user_data.get("role")

    if room_name:
        await sio.enter_room(sid, room_name)
    if role == "admin":
        await sio.enter_room(sid, "admins")

    await sio.save_session(sid, {"room": room_name, "role": role})
    teacher_sids.add(sid)


@sio.on("register_student")  # type: ignore
async def on_register_student(sid, data):
    print(f"[DEBUG] Menerima register_student dari SID={sid} data={data.get('hostname')}", flush=True)
    hostname = data.get("hostname", "Unknown-PC")
    device_id = data.get("device_id", hostname)
    diagnostics = data.get("diagnostics")

    device_status = upsert_client_and_diagnostics(device_id, hostname, diagnostics)
    name = device_status.get("name", hostname)
    student_room = name.split("-")[0].lower()

    connected_students[device_id] = {
        "sid": sid,
        "name": name,
        "device_id": device_id,
        "room": student_room,
        "telemetry": {"cpu": 0, "ram": 0, "open_windows": []},
        "mode": "grid",
    }

    for room in ["all", student_room]:
        await sio.enter_room(sid, room)
        await sio.emit("student_conencted", name, room=room)

    await sio.emit("update_config", STREAM_CONFIG, to=sid)

    if device_status["is_locked"]:
        await sio.emit(
            "command",
            {"action": "lock", "message": device_status["message"]},
            to=sid,
        )

    return {"ok": True}


@sio.on("student_frame")  # type: ignore
async def on_student_frame(sid, data):
    device_id = data.get("device_id", sid)
    telemetry = data.get("telemetry") or {}
    agent_version = telemetry.get("agent_version", "0.0.0")
    hostname = connected_students.get(device_id, {}).get("name", "Unknown-PC")

    if CURRENT_VERSION != "0.0.0" and agent_version != CURRENT_VERSION:
        update_payload = {
            "latest_version": CURRENT_VERSION,
            "client_password": "admin123",
            "sha256": CURRENT_SHA256,
            "download_url": CURRENT_URL_DOWNLOAD,
        }
        print(f"[DEBUG] payload update dikirim ke {device_id}: {update_payload}", flush=True)
        await sio.emit("trigger_update", update_payload, to=sid)

    payload = {
        "device_id": device_id,
        "hostname": hostname,
        "telemetry": telemetry,
        "image": data.get("image"),
    }

    target_rooms = ["all", str(hostname).split("-")[0].lower()]
    await sio.emit("update_student_card", payload, room=target_rooms)


@sio.on("directory_audit_response")  # type: ignore
async def on_directory_audit_response(sid, data):
    if isinstance(data, dict):
        data["sid"] = sid
    await sio.emit("directory_audit_result", data, room="admins")


@sio.on("enter_chat_room")  # type: ignore
async def on_enter_chat_room(sid, data):
    client_id = str((data or {}).get("client_id") or "").strip()
    if client_id:
        active_admin_chat_rooms[sid] = client_id


@sio.on("leave_chat_room")  # type: ignore
async def on_leave_chat_room(sid, data=None):
    active_admin_chat_rooms.pop(sid, None)


@sio.on("student_chat_message")  # type: ignore
async def on_student_chat_message(sid, data):
    client_id = (data.get("device_id") or "").strip()
    hostname = (data.get("hostname") or "Siswa").strip()
    text = (data.get("message") or "").strip()
    if not client_id or not text:
        return {"ok": False}

    is_admin_viewing = client_id in active_admin_chat_rooms.values()
    saved = await asyncio.to_thread(
        save_chat_message,
        client_id=client_id,
        sender_role="student",
        sender_name=hostname,
        message=text,
        is_read=1 if is_admin_viewing else 0,
    )
    saved["sid"] = sid

    await sio.emit("new_student_chat", saved, room="admins")
    return {"ok": True, "message_data": saved}


@sio.on("admin_chat_reply")  # type: ignore
async def on_admin_chat_reply(sid, data):
    client_id = (data.get("client_id") or "").strip()
    admin_name = (data.get("admin_name") or "Guru / Admin").strip()
    text = (data.get("message") or "").strip()
    if not client_id or not text:
        return {"ok": False}

    saved = await asyncio.to_thread(
        save_chat_message,
        client_id=client_id,
        sender_role="admin",
        sender_name=admin_name,
        message=text,
        is_read=0,
    )

    target_sid = connected_students.get(client_id, {}).get("sid")
    if target_sid:
        await sio.emit("chat_reply", saved, to=target_sid)

    await sio.emit("new_student_chat", saved, room="admins")
    return {"ok": True, "message_data": saved}


@sio.on("mark_student_read")  # type: ignore
async def on_mark_student_read(sid, data):
    client_id = (data.get("device_id") or data.get("client_id") or "").strip()
    if not client_id:
        return {"ok": False}

    updated = await asyncio.to_thread(mark_admin_messages_read, client_id)
    if updated > 0:
        await sio.emit("chat_messages_read", {"client_id": client_id}, room="admins")
    return {"ok": True, "updated": updated}


@sio.on("request_chat_history")  # type: ignore
async def on_request_chat_history(sid, data):
    client_id = (data.get("client_id") or data.get("device_id") or "").strip()
    requester = (data.get("role") or "admin").strip()
    if not client_id:
        return {"ok": False, "messages": []}

    if requester == "admin":
        active_admin_chat_rooms[sid] = client_id

    history = await asyncio.to_thread(
        get_chat_history_by_client,
        client_id,
        50,
        requester == "admin",
    )
    return {"ok": True, "client_id": client_id, "messages": history}


@sio.on("get_chat_overview")  # type: ignore
async def on_get_chat_overview(sid, data=None):
    items = await asyncio.to_thread(get_chat_overview)
    return {"ok": True, "items": items}


@sio.on("send_command")  # type: ignore
async def on_send_command(_, data):
    command = data.get("command", {})
    action = command.get("action")
    is_warning = command.get("is_warning", False)
    log_details = command.get("log_details", "Tidak ada catatan")
    executed_by = data.get("executed_by")

    raw_targets = data.get("device_ids") or []
    target_device_ids = (
        [dev_id for dev_id in raw_targets if dev_id]
        if isinstance(raw_targets, list)
        else []
    )
    if not target_device_ids:
        return

    target_sids = [
        connected_students[dev_id]["sid"]
        for dev_id in target_device_ids
        if dev_id in connected_students and connected_students[dev_id].get("sid")
    ]

    if action in ["lock", "unlock"]:
        is_locked = action == "lock"
        msg = command.get("message", "DIKUNCI OLEH GURU") if is_locked else ""
        pwd = command.get("password", "") if is_locked else ""
        update_clients_lock_status(
            device_ids=target_device_ids,
            is_locked=is_locked,
            message=msg,
            password=pwd,
        )

    record_activity_logs(
        client_ids=target_device_ids,
        action_type=action,
        details=log_details,
        executed_by=executed_by,
        is_warning=is_warning,
    )

    for target_sid in target_sids:
        await sio.emit("command", command, to=target_sid)


@sio.on("request_all_diagnostics")  # type: ignore
async def on_request_all_diagnostics(sid, data=None):
    target_id = data.get("device_id", "all") if isinstance(data, dict) else "all"
    include_apps = data.get("include_apps", True) if isinstance(data, dict) else True
    now = time.perf_counter()

    if target_id == "all":
        for dev_id in connected_students.keys():
            _diag_timers[dev_id] = now
        await sio.emit("request_pc_diagnostics", {"include_apps": include_apps}, room="all")
    else:
        student = connected_students.get(target_id)
        if student and student.get("sid"):
            _diag_timers[target_id] = now
            await sio.emit("request_pc_diagnostics", {"include_apps": include_apps}, to=student["sid"])


@sio.on("report_pc_diagnostics")  # type: ignore
async def on_report_pc_diagnostics(sid, data):
    t_recv = time.perf_counter()
    if not isinstance(data, dict):
        return

    device_id = data.get("device_id")
    if not device_id:
        for dev_id, info in connected_students.items():
            if info.get("sid") == sid:
                device_id = dev_id
                break
    if not device_id:
        return

    student = connected_students.get(device_id, {})
    hostname = student.get("name", device_id)

    await asyncio.to_thread(upsert_client_and_diagnostics, device_id, hostname, data)
    all_devices = await asyncio.to_thread(get_all_diagnostics)
    updated_device = next((d for d in all_devices if d["client_id"] == device_id), None)

    if updated_device:
        await sio.emit("pc_diagnostics_updated", updated_device)

    t_done = time.perf_counter()
    t_start = _diag_timers.pop(device_id, None)
    db_ms = round((t_done - t_recv) * 1000, 2)

    if t_start is not None:
        rtt_ms = round((t_recv - t_start) * 1000, 2)
        total_ms = round((t_done - t_start) * 1000, 2)
        print(
            f"[DIAG SPEED] {hostname} ({device_id}) | "
            f"Socket+Scan RTT: {rtt_ms} ms | DB+Broadcast: {db_ms} ms | Total: {total_ms} ms",
            flush=True,
        )
    else:
        print(
            f"[DIAG SPEED] {hostname} ({device_id}) | "
            f"Initial Report | DB+Broadcast: {db_ms} ms",
            flush=True,
        )


@sio.on("verify_unlock_password")  # type: ignore
async def on_verify_unlock_password(sid, data):
    device_id = (data or {}).get("device_id")
    input_password = (data or {}).get("password", "").strip()
    if not device_id:
        return {"success": False, "message": "Device ID tidak terdeteksi."}

    return await verify_client_password(
        input_password=input_password,
        device_id=device_id,
        sid=sid,
        sio=sio,
    )


socket_app = socketio.ASGIApp(sio, app)