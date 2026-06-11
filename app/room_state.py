from __future__ import annotations

import os
from typing import Dict, List, Optional, Set, Tuple

from .models import Room, RoomType, User
from .storage import JsonStorage
from .utils import next_id
from .auth import get_auth_service


ROOMS_FILE = os.path.join("data", "rooms.json")


class RoomState:
    def __init__(self):
        self._rooms: Dict[str, Room] = {}
        self._storage = JsonStorage(ROOMS_FILE, [])
        self._load()

    def _load(self):
        data = self._storage.load()
        for item in data:
            room = Room.from_dict(item)
            self._rooms[room.id] = room

    async def _save(self):
        data = [r.to_dict() for r in self._rooms.values()]
        self._storage.set(data)
        await self._storage.flush()

    def create_room(
        self,
        name: str,
        room_type: RoomType,
        creator_id: str,
        member_ids: Optional[List[str]] = None,
    ) -> Tuple[Optional[Room], Optional[str]]:
        if room_type == RoomType.DIRECT:
            if not member_ids or len(member_ids) != 2:
                return None, "direct房间必须有2个成员"
            existing = self.find_direct_room(member_ids[0], member_ids[1])
            if existing:
                return existing, None
        members = set(member_ids or [])
        members.add(creator_id)
        room = Room(
            id=next_id(),
            name=name,
            type=room_type,
            creator_id=creator_id,
            member_ids=members,
        )
        self._rooms[room.id] = room
        import asyncio
        asyncio.ensure_future(self._save())
        return room, None

    def find_direct_room(self, user_a: str, user_b: str) -> Optional[Room]:
        pair = {user_a, user_b}
        for r in self._rooms.values():
            if r.type == RoomType.DIRECT and r.member_ids == pair:
                return r
        return None

    def get_room(self, room_id: str) -> Optional[Room]:
        return self._rooms.get(room_id)

    def list_rooms_for_user(self, user_id: str) -> List[Room]:
        result = []
        for r in self._rooms.values():
            if r.archived:
                continue
            if r.type == RoomType.PUBLIC:
                result.append(r)
            elif user_id in r.member_ids:
                result.append(r)
        return result

    def is_member(self, room_id: str, user_id: str) -> bool:
        room = self._rooms.get(room_id)
        if not room:
            return False
        return user_id in room.member_ids

    def check_member(self, room_id: str, user_id: str) -> bool:
        return self.is_member(room_id, user_id)

    def get_members(self, room_id: str) -> List[User]:
        room = self._rooms.get(room_id)
        if not room:
            return []
        auth = get_auth_service()
        users = []
        for uid in room.member_ids:
            user = auth.get_or_create_user(uid)
            users.append(user)
        return users

    def add_member(self, room_id: str, user_id: str) -> Tuple[bool, Optional[str]]:
        room = self._rooms.get(room_id)
        if not room:
            return False, "房间不存在"
        if room.archived:
            return False, "房间已归档"
        if room.type == RoomType.PRIVATE:
            return False, "私有房间需要邀请"
        if user_id in room.member_ids:
            return True, None
        room.member_ids.add(user_id)
        import asyncio
        asyncio.ensure_future(self._save())
        return True, None

    def remove_member(self, room_id: str, user_id: str) -> Tuple[bool, Optional[str]]:
        room = self._rooms.get(room_id)
        if not room:
            return False, "房间不存在"
        if user_id not in room.member_ids:
            return True, None
        room.member_ids.discard(user_id)
        if room.creator_id == user_id:
            room.archived = True
        if room.type == RoomType.DIRECT and len(room.member_ids) < 2:
            room.archived = True
        import asyncio
        asyncio.ensure_future(self._save())
        return True, None


_room_state: Optional[RoomState] = None


def get_room_state() -> RoomState:
    global _room_state
    if _room_state is None:
        _room_state = RoomState()
    return _room_state
