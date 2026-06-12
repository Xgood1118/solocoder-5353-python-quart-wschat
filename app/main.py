from __future__ import annotations

import os
import time
import asyncio
import json

from dotenv import load_dotenv
from quart import Quart, request, jsonify, websocket, abort

load_dotenv()

from .models import RoomType
from .auth import get_auth_service, require_auth, get_ws_user_id
from .room_state import get_room_state
from .history_store import get_history_store
from .connection_manager import get_connection_manager
from .message_router import get_message_router
from .censor import get_censor_service


app = Quart(__name__)


@app.errorhandler(400)
async def bad_request(e):
    return {"code": 400, "msg": str(e)}, 400


@app.errorhandler(401)
async def unauthorized(e):
    return {"code": 401, "msg": str(e)}, 401


@app.errorhandler(403)
async def forbidden(e):
    return {"code": 403, "msg": str(e)}, 403


@app.errorhandler(404)
async def not_found(e):
    return {"code": 404, "msg": str(e)}, 404


@app.errorhandler(500)
async def server_error(e):
    return {"code": 500, "msg": "服务器内部错误"}, 500


@app.errorhandler(Exception)
async def handle_exception(e):
    return {"code": 500, "msg": str(e)}, 500


@app.route("/auth/login", methods=["POST"])
async def login():
    data = await request.get_json() or {}
    user_id = data.get("user_id")
    password = data.get("password")
    if not user_id or not password:
        return {"code": 400, "msg": "user_id和password不能为空"}, 400
    token = await get_auth_service().login(user_id, password)
    if not token:
        return {"code": 401, "msg": "登录失败"}, 401
    return {"code": 0, "msg": "ok", "data": {"token": token}}


@app.route("/rooms", methods=["GET"])
@require_auth
async def list_rooms():
    user_id = request.user_id
    rooms = get_room_state().list_rooms_for_user(user_id)
    return {
        "code": 0,
        "msg": "ok",
        "data": [r.to_dict() for r in rooms],
    }


@app.route("/rooms", methods=["POST"])
@require_auth
async def create_room():
    data = await request.get_json() or {}
    name = data.get("name", "")
    type_str = data.get("type", "public")
    member_ids = data.get("member_ids", [])
    try:
        room_type = RoomType(type_str)
    except ValueError:
        return {"code": 400, "msg": "无效的房间类型"}, 400
    user_id = request.user_id
    room, err = get_room_state().create_room(
        name=name, room_type=room_type, creator_id=user_id, member_ids=member_ids
    )
    if not room:
        return {"code": 400, "msg": err or "创建房间失败"}, 400
    if room_type != RoomType.DIRECT:
        await get_message_router().broadcast_member_update(room.id)
    return {"code": 0, "msg": "ok", "data": room.to_dict()}


@app.route("/rooms/<room_id>/join", methods=["POST"])
@require_auth
async def join_room(room_id: str):
    user_id = request.user_id
    ok, err = await get_message_router().handle_user_join_room(user_id, room_id)
    if not ok:
        return {"code": 400, "msg": err}, 400
    return {"code": 0, "msg": "ok"}


@app.route("/rooms/<room_id>/leave", methods=["POST"])
@require_auth
async def leave_room(room_id: str):
    user_id = request.user_id
    ok, err = await get_message_router().handle_user_leave_room(user_id, room_id)
    if not ok:
        return {"code": 400, "msg": err}, 400
    return {"code": 0, "msg": "ok"}


@app.route("/rooms/<room_id>/members", methods=["GET"])
@require_auth
async def get_room_members(room_id: str):
    user_id = request.user_id
    rs = get_room_state()
    if not rs.is_member(room_id, user_id):
        room = rs.get_room(room_id)
        if not room or room.type != RoomType.PUBLIC:
            return {"code": 403, "msg": "无权限查看"}, 403
    members = rs.get_members(room_id)
    return {
        "code": 0,
        "msg": "ok",
        "data": [m.to_dict() for m in members],
    }


@app.route("/rooms/<room_id>/messages", methods=["GET"])
@require_auth
async def get_room_messages(room_id: str):
    user_id = request.user_id
    rs = get_room_state()
    if not rs.is_member(room_id, user_id):
        room = rs.get_room(room_id)
        if not room or room.type != RoomType.PUBLIC:
            return {"code": 403, "msg": "无权限查看"}, 403
    before = request.args.get("before")
    try:
        limit = int(request.args.get("limit", "50"))
    except ValueError:
        limit = 50
    messages, has_more = get_history_store().get_messages(room_id, before, limit)
    return {
        "code": 0,
        "msg": "ok",
        "data": {
            "messages": [m.to_dict() for m in messages],
            "has_more": has_more,
        },
    }


@app.route("/rooms/<room_id>/messages", methods=["POST"])
@require_auth
async def send_room_message(room_id: str):
    data = await request.get_json() or {}
    content = data.get("content", "")
    if not content:
        return {"code": 400, "msg": "内容不能为空"}, 400
    user_id = request.user_id
    msg, err = await get_message_router().handle_send_message(
        user_id, room_id, content
    )
    if not msg:
        return {"code": 400, "msg": err or "发送失败"}, 400
    return {"code": 0, "msg": "ok", "data": msg.to_dict()}


@app.route("/notifications/unread", methods=["GET"])
@require_auth
async def get_unread_notifications():
    user_id = request.user_id
    mentions = get_message_router().get_unread_mentions(user_id)
    return {"code": 0, "msg": "ok", "data": {"mentions": mentions}}


@app.route("/notifications/ack", methods=["POST"])
@require_auth
async def ack_notifications():
    data = await request.get_json() or {}
    message_ids = data.get("message_ids", [])
    user_id = request.user_id
    get_message_router().ack_mentions(user_id, message_ids)
    return {"code": 0, "msg": "ok"}


@app.route("/admin/censor/reload", methods=["POST"])
async def reload_censor():
    get_censor_service().reload()
    return {"code": 0, "msg": "ok"}


@app.websocket("/ws")
async def ws_endpoint():
    user_id = get_ws_user_id()
    cm = get_connection_manager()
    mr = get_message_router()
    if not user_id:
        try:
            await websocket.send_json({"type": "error", "code": 401, "msg": "token无效"})
        except Exception:
            pass
        return
    cm.set_callbacks(
        on_user_online=lambda uid: asyncio.ensure_future(mr.handle_user_online(uid)),
        on_user_offline=lambda uid: asyncio.ensure_future(mr.handle_user_disconnect(uid)),
    )
    cm.register(user_id, websocket._get_current_object())
    try:
        while True:
            try:
                raw = await websocket.receive()
                if raw is None:
                    break
                if isinstance(raw, bytes):
                    raw = raw.decode("utf-8")
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    await cm.send_error(websocket._get_current_object(), 400, "无效的JSON格式")
                    continue
                msg_type = data.get("type")
                if msg_type == "ping":
                    cm.record_ping(websocket._get_current_object())
                    try:
                        await websocket.send_json({"type": "pong", "timestamp": int(time.time() * 1000)})
                    except Exception:
                        break
                elif msg_type == "send_message":
                    room_id = data.get("room_id")
                    content = data.get("content", "")
                    if not room_id or not content:
                        await cm.send_error(
                            websocket._get_current_object(), 400, "room_id和content不能为空"
                        )
                        continue
                    msg, err = await mr.handle_send_message(user_id, room_id, content)
                    if not msg:
                        await cm.send_error(
                            websocket._get_current_object(), 400, err or "发送失败"
                        )
                else:
                    await cm.send_error(
                        websocket._get_current_object(), 400, f"未知消息类型: {msg_type}"
                    )
            except Exception as e:
                break
    finally:
        cm.unregister(websocket._get_current_object())


async def _heartbeat_check():
    while True:
        await asyncio.sleep(15)
        cm = get_connection_manager()
        stale = cm.check_stale(60)
        for ws in stale:
            try:
                await ws.close(1000, "ping timeout")
            except Exception:
                pass
            cm.unregister(ws)


@app.before_serving
async def startup():
    asyncio.ensure_future(_heartbeat_check())


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    app.run(host="0.0.0.0", port=port)
