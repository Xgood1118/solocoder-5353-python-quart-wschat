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
    monkeypatch.setattr(_auth_mod, "USERS_FILE", os.path.join(TEST_DATA_DIR, "users.json"))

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
async def test_login_password(auth):
    token1 = await auth.login("alice", "password123")
    assert token1 is not None

    token2 = await auth.login("alice", "wrongpass")
    assert token2 is None

    token3 = await auth.login("alice", "password123")
    assert token3 is not None

    token4 = await auth.login("bob", "newpass")
    assert token4 is not None


@pytest.mark.asyncio
async def test_send_message_success(auth, room_state, history_store, message_router):
    await auth.login("user1", "pass")
    await auth.login("user2", "pass")
    auth.get_or_create_user("user1", nickname="用户1")
    auth.get_or_create_user("user2", nickname="用户2")

    room, err = room_state.create_room("测试房间", RoomType.PUBLIC, "user1", ["user1", "user2"])
    assert err is None
    assert room is not None

    msg, err = await message_router.handle_send_message("user1", room.id, "你好")
    assert err is None
    assert msg is not None
    assert msg.content == "你好"
    assert msg.sender_id == "user1"
    assert msg.room_id == room.id

    stored, has_more = history_store.get_messages(room.id)
    assert len(stored) == 1
    assert stored[0].id == msg.id


@pytest.mark.asyncio
async def test_send_message_not_member(auth, room_state, message_router):
    await auth.login("user1", "pass")
    await auth.login("user2", "pass")
    auth.get_or_create_user("user1", nickname="用户1")
    auth.get_or_create_user("user2", nickname="用户2")

    room, _ = room_state.create_room("房间", RoomType.PUBLIC, "user1", ["user1"])

    msg, err = await message_router.handle_send_message("user2", room.id, "hi")
    assert msg is None
    assert "成员" in err


@pytest.mark.asyncio
async def test_send_message_censor(auth, room_state, history_store, message_router, censor):
    await auth.login("u1", "pass")
    auth.get_or_create_user("u1", nickname="用户1")
    room, _ = room_state.create_room("r", RoomType.PUBLIC, "u1", ["u1"])

    msg, _ = await message_router.handle_send_message("u1", room.id, "这里有违禁词哦")
    assert msg is not None
    assert "违禁词" not in msg.content
    assert "***" in msg.content


@pytest.mark.asyncio
async def test_at_mention(auth, room_state, message_router):
    await auth.login("u1", "pass")
    await auth.login("u2", "pass")
    auth.get_or_create_user("u1", nickname="小明")
    auth.get_or_create_user("u2", nickname="小红")

    room, _ = room_state.create_room("r", RoomType.PUBLIC, "u1", ["u1", "u2"])

    msg, err = await message_router.handle_send_message("u1", room.id, "@小红 你好")
    assert err is None
    assert msg.type.value == "at_mention"
    assert "u2" in msg.mentioned_user_ids

    unread = message_router.get_unread_mentions("u2")
    assert len(unread) == 1
    assert unread[0]["message_id"] == msg.id

    message_router.ack_mentions("u2", [msg.id])
    assert len(message_router.get_unread_mentions("u2")) == 0


@pytest.mark.asyncio
async def test_at_all(auth, room_state, message_router):
    await auth.login("u1", "pass")
    await auth.login("u2", "pass")
    await auth.login("u3", "pass")
    auth.get_or_create_user("u1", nickname="小明")
    auth.get_or_create_user("u2", nickname="小红")
    auth.get_or_create_user("u3", nickname="小刚")

    room, _ = room_state.create_room("中文房间", RoomType.PUBLIC, "u1", ["u1", "u2", "u3"])

    msg, err = await message_router.handle_send_message("u1", room.id, "@all 大家好")
    assert err is None, f"@all 出错: {err}"
    assert msg is not None
    assert msg.type.value == "at_mention"
    assert "u2" in msg.mentioned_user_ids
    assert "u3" in msg.mentioned_user_ids
    assert "u1" in msg.mentioned_user_ids

    unread_u2 = message_router.get_unread_mentions("u2")
    assert len(unread_u2) == 1
    unread_u3 = message_router.get_unread_mentions("u3")
    assert len(unread_u3) == 1


@pytest.mark.asyncio
async def test_join_leave_room(auth, room_state, message_router):
    await auth.login("u1", "pass")
    await auth.login("u2", "pass")
    auth.get_or_create_user("u1", "用户1")
    auth.get_or_create_user("u2", "用户2")

    room, _ = room_state.create_room("r", RoomType.PUBLIC, "u1", ["u1"])

    ok, err = await message_router.handle_user_join_room("u2", room.id)
    assert ok, err
    assert "u2" in room.member_ids

    ok, err = await message_router.handle_user_leave_room("u2", room.id)
    assert ok, err
    assert "u2" not in room.member_ids


def test_snowflake_unique():
    from app.utils.snowflake import Snowflake
    gen = Snowflake(1)
    ids = {gen.generate() for _ in range(1000)}
    assert len(ids) == 1000


@pytest.mark.asyncio
async def test_direct_room(auth, room_state):
    await auth.login("u1", "pass")
    await auth.login("u2", "pass")
    auth.get_or_create_user("u1", "用户1")
    auth.get_or_create_user("u2", "用户2")

    room, err = room_state.create_room("私聊", RoomType.DIRECT, "u1", ["u1", "u2"])
    assert err is None
    assert room.type == RoomType.DIRECT
    assert len(room.member_ids) == 2

    room2, err = room_state.create_room("私聊2", RoomType.DIRECT, "u2", ["u2", "u1"])
    assert err is None
    assert room2.id == room.id


@pytest.mark.asyncio
async def test_history_pagination(auth, room_state, history_store, message_router):
    await auth.login("u1", "pass")
    auth.get_or_create_user("u1", "用户1")
    room, _ = room_state.create_room("r", RoomType.PUBLIC, "u1", ["u1"])

    msg_ids = []
    for i in range(10):
        msg, _ = await message_router.handle_send_message("u1", room.id, f"msg{i}")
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


@pytest.mark.asyncio
async def test_user_persistence(auth):
    await auth.login("alice", "mypass")
    auth.get_or_create_user("alice", "爱丽丝")
    await auth._save()

    auth2 = AuthService()
    user = auth2.get_user("alice")
    assert user is not None
    assert user.nickname == "爱丽丝"

    token = await auth2.login("alice", "mypass")
    assert token is not None

    token_wrong = await auth2.login("alice", "wrong")
    assert token_wrong is None


def test_censor_file_created(censor):
    import app.censor as cm
    assert os.path.exists(cm.CENSOR_FILE)
    censor2 = CensorService()
    assert len(censor2._words) > 0
    result = censor2.check("这里有违禁词")
    assert "违禁词" not in result
    assert "***" in result
