from __future__ import annotations

import re
import time
from typing import Dict, List, Optional, Any, Tuple

from .models import Message, MessageType, MentionNotification, User, Room
from .utils import next_id
from .room_state import get_room_state
from .history_store import get_history_store
from .connection_manager import get_connection_manager
from .censor import get_censor_service
from .auth import get_auth_service


AT_PATTERN = re.compile(r"@(\S+)")


class MessageRouter:
    def __init__(self):
        self._unread_mentions: Dict[str, List[MentionNotification]] = {}

    def _extract_mentions(
        self, content: str, room: Room
    ) -> Tuple[List[str], bool]:
        mentioned_user_ids: List[str] = []
        at_all = False
        auth = get_auth_service()
        try:
            matches = AT_PATTERN.findall(content)
        except Exception:
            matches = []
        for name in matches:
            if name == "all":
                at_all = True
                continue
            try:
                for uid in room.member_ids:
                    user = auth.get_user(uid)
                    if user and user.nickname == name:
                        if uid not in mentioned_user_ids:
                            mentioned_user_ids.append(uid)
                        break
            except Exception:
                continue
        if at_all:
            try:
                for uid in room.member_ids:
                    if uid not in mentioned_user_ids:
                        mentioned_user_ids.append(uid)
            except Exception:
                pass
        return mentioned_user_ids, at_all

    def add_mention(self, user_id: str, room_id: str, message_id: str):
        if user_id not in self._unread_mentions:
            self._unread_mentions[user_id] = []
        self._unread_mentions[user_id].append(
            MentionNotification(room_id=room_id, message_id=message_id)
        )

    def get_unread_mentions(self, user_id: str) -> List[Dict[str, Any]]:
        items = self._unread_mentions.get(user_id, [])
        return [m.to_dict() for m in items]

    def ack_mentions(self, user_id: str, message_ids: List[str]):
        if user_id not in self._unread_mentions:
            return
        mid_set = set(message_ids)
        self._unread_mentions[user_id] = [
            m for m in self._unread_mentions[user_id] if m.message_id not in mid_set
        ]

    async def send_system_message(
        self, room_id: str, content: str, sender_id: str = "system"
    ) -> Optional[Message]:
        room = get_room_state().get_room(room_id)
        if not room:
            return None
        msg = Message(
            id=next_id(),
            room_id=room_id,
            sender_id=sender_id,
            content=content,
            type=MessageType.SYSTEM,
        )
        await get_history_store().append(room_id, msg)
        cm = get_connection_manager()
        members = list(room.member_ids)
        await cm.broadcast_to_users(
            members, {"type": "new_message", "message": msg.to_dict()}
        )
        return msg

    async def broadcast_member_update(self, room_id: str):
        room = get_room_state().get_room(room_id)
        if not room:
            return
        members = get_room_state().get_members(room_id)
        cm = get_connection_manager()
        await cm.broadcast_to_users(
            list(room.member_ids),
            {
                "type": "room_member_updated",
                "members": [m.to_dict() for m in members],
            },
        )

    async def handle_send_message(
        self, user_id: str, room_id: str, content: str
    ) -> Tuple[Optional[Message], Optional[str]]:
        try:
            rs = get_room_state()
            room = rs.get_room(room_id)
            if not room:
                return None, "房间不存在"
            if not rs.check_member(room_id, user_id):
                return None, "你不是该房间成员"
            if room.archived:
                return None, "房间已归档"

            censor = get_censor_service()
            clean_content = censor.check(content)

            mentioned_ids, at_all = self._extract_mentions(clean_content, room)
            has_mention = len(mentioned_ids) > 0 or at_all

            msg_type = MessageType.AT_MENTION if has_mention else MessageType.NORMAL

            msg = Message(
                id=next_id(),
                room_id=room_id,
                sender_id=user_id,
                content=clean_content,
                type=msg_type,
                mentioned_user_ids=mentioned_ids,
            )

            await get_history_store().append(room_id, msg)

            cm = get_connection_manager()
            await cm.broadcast_to_users(
                list(room.member_ids),
                {"type": "new_message", "message": msg.to_dict()},
                exclude={user_id},
            )

            if has_mention:
                for uid in mentioned_ids:
                    if uid == user_id:
                        continue
                    try:
                        self.add_mention(uid, room_id, msg.id)
                        await cm.send_to_user(
                            uid,
                            {
                                "type": "mention_notification",
                                "room_id": room_id,
                                "message_id": msg.id,
                            },
                        )
                    except Exception:
                        continue

            return msg, None
        except Exception as e:
            return None, f"发送失败: {str(e)}"

    async def handle_user_join_room(self, user_id: str, room_id: str) -> Tuple[bool, str]:
        rs = get_room_state()
        ok, err = rs.add_member(room_id, user_id)
        if not ok:
            return False, err or "加入房间失败"
        auth = get_auth_service()
        user = auth.get_or_create_user(user_id)
        await self.send_system_message(room_id, f"{user.nickname} 加入了房间")
        await self.broadcast_member_update(room_id)
        cm = get_connection_manager()
        room = rs.get_room(room_id)
        if room:
            await cm.broadcast_to_users(
                list(room.member_ids),
                {"type": "user_joined", "user": user.to_dict()},
            )
        return True, ""

    async def handle_user_leave_room(self, user_id: str, room_id: str) -> Tuple[bool, str]:
        rs = get_room_state()
        ok, err = rs.remove_member(room_id, user_id)
        if not ok:
            return False, err or "退出房间失败"
        auth = get_auth_service()
        user = auth.get_or_create_user(user_id)
        room = rs.get_room(room_id)
        if room and not room.archived:
            await self.send_system_message(room_id, f"{user.nickname} 离开了房间")
            cm = get_connection_manager()
            await cm.broadcast_to_users(
                list(room.member_ids),
                {"type": "user_left", "user_id": user_id},
            )
            await self.broadcast_member_update(room_id)
        return True, ""

    async def handle_user_online(self, user_id: str):
        cm = get_connection_manager()
        unread = self.get_unread_mentions(user_id)
        if unread:
            await cm.send_to_user(
                user_id,
                {"type": "unread_mentions", "mentions": unread},
            )

    async def handle_user_disconnect(self, user_id: str):
        pass


_message_router: Optional[MessageRouter] = None


def get_message_router() -> MessageRouter:
    global _message_router
    if _message_router is None:
        _message_router = MessageRouter()
    return _message_router
