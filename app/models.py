from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import List, Set, Optional, Dict, Any
from enum import Enum
from datetime import datetime, timezone


def _now_ts() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


class UserStatus(str, Enum):
    ONLINE = "online"
    OFFLINE = "offline"
    AWAY = "away"


class RoomType(str, Enum):
    PUBLIC = "public"
    PRIVATE = "private"
    DIRECT = "direct"


class MessageType(str, Enum):
    NORMAL = "normal"
    SYSTEM = "system"
    AT_MENTION = "at_mention"


@dataclass
class User:
    id: str
    nickname: str
    avatar_url: str = ""
    last_active: int = field(default_factory=_now_ts)
    status: UserStatus = UserStatus.OFFLINE

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["status"] = self.status.value
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "User":
        return cls(
            id=data["id"],
            nickname=data["nickname"],
            avatar_url=data.get("avatar_url", ""),
            last_active=data.get("last_active", _now_ts()),
            status=UserStatus(data.get("status", "offline")),
        )


@dataclass
class Room:
    id: str
    name: str
    type: RoomType
    creator_id: str
    member_ids: Set[str] = field(default_factory=set)
    created_at: int = field(default_factory=_now_ts)
    archived: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "type": self.type.value,
            "creator_id": self.creator_id,
            "member_ids": list(self.member_ids),
            "created_at": self.created_at,
            "archived": self.archived,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Room":
        return cls(
            id=data["id"],
            name=data["name"],
            type=RoomType(data["type"]),
            creator_id=data["creator_id"],
            member_ids=set(data.get("member_ids", [])),
            created_at=data.get("created_at", _now_ts()),
            archived=data.get("archived", False),
        )


@dataclass
class Message:
    id: str
    room_id: str
    sender_id: str
    content: str
    timestamp: int = field(default_factory=_now_ts)
    type: MessageType = MessageType.NORMAL
    read_count: int = 0
    mentioned_user_ids: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["type"] = self.type.value
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Message":
        return cls(
            id=data["id"],
            room_id=data["room_id"],
            sender_id=data["sender_id"],
            content=data["content"],
            timestamp=data.get("timestamp", _now_ts()),
            type=MessageType(data.get("type", "normal")),
            read_count=data.get("read_count", 0),
            mentioned_user_ids=data.get("mentioned_user_ids", []),
        )


@dataclass
class MentionNotification:
    room_id: str
    message_id: str
    mentioned_at: int = field(default_factory=_now_ts)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MentionNotification":
        return cls(
            room_id=data["room_id"],
            message_id=data["message_id"],
            mentioned_at=data.get("mentioned_at", _now_ts()),
        )


@dataclass
class ApiError:
    code: int
    msg: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
