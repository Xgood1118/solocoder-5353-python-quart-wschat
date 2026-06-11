from __future__ import annotations

import os
import sys
import shutil
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["JWT_SECRET"] = "test-secret"
os.environ["MACHINE_ID"] = "1"

TEST_DATA_DIR = tempfile.mkdtemp(prefix="wschat_test_")
os.makedirs(os.path.join(TEST_DATA_DIR, "messages"), exist_ok=True)

from app.models import RoomType
from app.auth import AuthService
from app.censor import CensorService
from app.room_state import RoomState
from app.history_store import HistoryStore
from app.message_router import MessageRouter
from app.connection_manager import ConnectionManager
import app.auth as _auth_mod
import app.room_state as _rs_mod
import app.history_store as _hs_mod
import app.message_router as _mr_mod
import app.connection_manager as _cm_mod
import app.censor as _censor_mod


@pytest.fixture(autouse=True)
def _reset_singletons(monkeypatch):
    monkeypatch.setattr(_rs_mod, "ROOMS_FILE", os.path.join(TEST_DATA_DIR, "rooms.json"))
    monkeypatch.setattr(_hs_mod, "MESSAGES_DIR", os.path.join(TEST_DATA_DIR, "messages"))
    monkeypatch.setattr(_censor_mod, "CENSOR_FILE", os.path.join(TEST_DATA_DIR, "censor_words.txt"))

    censor_path = os.path.join(TEST_DATA_DIR, "censor_words.txt")
    with open(censor_path, "w", encoding="utf-8") as f:
        f.write("违禁词\n敏感词\n")

    _auth_mod._auth_service = None
    _rs_mod._room_state = None
    _hs_mod._history_store = None
    _mr_mod._message_router = None
    _cm_mod._connection_manager = None

    yield

    for f in os.listdir(TEST_DATA_DIR):
        p = os.path.join(TEST_DATA_DIR, f)
        if os.path.isdir(p):
            shutil.rmtree(p, ignore_errors=True)
        else:
            try:
                os.remove(p)
            except OSError:
                pass


@pytest.fixture
def auth():
    return _auth_mod.get_auth_service()


@pytest.fixture
def censor():
    return _censor_mod.get_censor_service()


@pytest.fixture
def room_state():
    return _rs_mod.get_room_state()


@pytest.fixture
def history_store():
    return _hs_mod.get_history_store()


@pytest.fixture
def message_router():
    return _mr_mod.get_message_router()


@pytest.fixture
def conn_manager():
    return _cm_mod.get_connection_manager()


@pytest.mark.asyncio
async def test_send_message_success(auth, room_state, history_store, message_router):
    uid1 = "user1"
    uid2 = "user2"
    auth.get_or_create_user(uid1, nickname="用户1")
    auth.get_or_create_user(uid2, nickname="用户2")

    room, err = room_state.create_room("测试房间", RoomType.PUBLIC, uid1, [uid1, uid2])
    assert err is None
    assert room is not None

    msg, err = await message_router.handle_send_message(uid1, room.id, "你好")
    assert err is None
    assert msg is not None
    assert msg.content == "你好"
    assert msg.sender_id == uid1
    assert msg.room_id == room.id

    stored, has_more = history_store.get_messages(room.id)
    assert len(stored) == 1
    assert stored[0].id == msg.id


@pytest.mark.asyncio
async def test_send_message_not_member(auth, room_state, message_router):
    uid1 = "user1"
    uid2 = "user2"
    auth.get_or_create_user(uid1, nickname="用户1")
    auth.get_or_create_user(uid2, nickname="用户2")

    room, _ = room_state.create_room("房间", RoomType.PUBLIC, uid1, [uid1])

    msg, err = await message_router.handle_send_message(uid2, room.id, "hi")
    assert msg is None
    assert "成员" in err


@pytest.mark.asyncio
async def test_send_message_censor(auth, room_state, history_store, message_router):
    uid = "u1"
    auth.get_or_create_user(uid, nickname="用户1")
    room, _ = room_state.create_room("r", RoomType.PUBLIC, uid, [uid])

    msg, _ = await message_router.handle_send_message(uid, room.id, "这里有违禁词哦")
    assert msg is not None
    assert "违禁词" not in msg.content
    assert "***" in msg.content


@pytest.mark.asyncio
async def test_at_mention(auth, room_state, message_router):
    uid1 = "u1"
    uid2 = "u2"
    auth.get_or_create_user(uid1, nickname="小明")
    auth.get_or_create_user(uid2, nickname="小红")

    room, _ = room_state.create_room("r", RoomType.PUBLIC, uid1, [uid1, uid2])

    msg, err = await message_router.handle_send_message(uid1, room.id, "@小红 你好")
    assert err is None
    assert msg.type.value == "at_mention"
    assert uid2 in msg.mentioned_user_ids

    unread = message_router.get_unread_mentions(uid2)
    assert len(unread) == 1
    assert unread[0]["message_id"] == msg.id

    message_router.ack_mentions(uid2, [msg.id])
    assert len(message_router.get_unread_mentions(uid2)) == 0


@pytest.mark.asyncio
async def test_join_leave_room(auth, room_state, message_router):
    uid1 = "u1"
    uid2 = "u2"
    auth.get_or_create_user(uid1, "用户1")
    auth.get_or_create_user(uid2, "用户2")

    room, _ = room_state.create_room("r", RoomType.PUBLIC, uid1, [uid1])

    ok, err = await message_router.handle_user_join_room(uid2, room.id)
    assert ok, err
    assert uid2 in room.member_ids

    ok, err = await message_router.handle_user_leave_room(uid2, room.id)
    assert ok, err
    assert uid2 not in room.member_ids


def test_snowflake_unique():
    from app.utils.snowflake import Snowflake
    gen = Snowflake(1)
    ids = {gen.generate() for _ in range(1000)}
    assert len(ids) == 1000


@pytest.mark.asyncio
async def test_direct_room(auth, room_state):
    uid1 = "u1"
    uid2 = "u2"
    auth.get_or_create_user(uid1, "用户1")
    auth.get_or_create_user(uid2, "用户2")

    room, err = room_state.create_room("私聊", RoomType.DIRECT, uid1, [uid1, uid2])
    assert err is None
    assert room.type == RoomType.DIRECT
    assert len(room.member_ids) == 2

    room2, err = room_state.create_room("私聊2", RoomType.DIRECT, uid2, [uid2, uid1])
    assert err is None
    assert room2.id == room.id


@pytest.mark.asyncio
async def test_history_pagination(auth, room_state, history_store, message_router):
    uid = "u1"
    auth.get_or_create_user(uid, "用户1")
    room, _ = room_state.create_room("r", RoomType.PUBLIC, uid, [uid])

    msg_ids = []
    for i in range(10):
        msg, _ = await message_router.handle_send_message(uid, room.id, f"msg{i}")
        msg_ids.append(msg.id)

    page1, has_more = history_store.get_messages(room.id, limit=5)
    assert len(page1) == 5
    assert has_more is True
    assert page1[0].id == msg_ids[-1]
    assert page1[-1].id == msg_ids[-5]

    page2, has_more = history_store.get_messages(room.id, before=msg_ids[-5], limit=5)
    assert len(page2) == 5
    assert has_more is False
    assert page2[0].id == msg_ids[-6]
    assert page2[-1].id == msg_ids[0]
