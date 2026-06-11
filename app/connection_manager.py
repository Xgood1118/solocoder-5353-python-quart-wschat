from __future__ import annotations

import asyncio
import time
from typing import Dict, Set, List, Any, Callable, Optional

from .models import User, UserStatus
from .auth import get_auth_service


WS = Any


class ConnectionManager:
    def __init__(self):
        self._connections: Dict[str, Set[WS]] = {}
        self._last_ping: Dict[WS, int] = {}
        self._ws_to_user: Dict[WS, str] = {}
        self._on_user_offline: Optional[Callable[[str], None]] = None
        self._on_user_online: Optional[Callable[[str], None]] = None

    def set_callbacks(
        self,
        on_user_online: Optional[Callable[[str], None]] = None,
        on_user_offline: Optional[Callable[[str], None]] = None,
    ):
        self._on_user_online = on_user_online
        self._on_user_offline = on_user_offline

    def register(self, user_id: str, ws: WS):
        was_offline = user_id not in self._connections or len(self._connections[user_id]) == 0
        self._connections.setdefault(user_id, set()).add(ws)
        self._ws_to_user[ws] = user_id
        self._last_ping[ws] = int(time.time())
        auth = get_auth_service()
        user = auth.get_user(user_id)
        if user:
            user.status = UserStatus.ONLINE
            user.last_active = int(time.time() * 1000)
        if was_offline and self._on_user_online:
            self._on_user_online(user_id)

    def unregister(self, ws: WS):
        user_id = self._ws_to_user.pop(ws, None)
        self._last_ping.pop(ws, None)
        if user_id and user_id in self._connections:
            self._connections[user_id].discard(ws)
            if len(self._connections[user_id]) == 0:
                del self._connections[user_id]
                auth = get_auth_service()
                user = auth.get_user(user_id)
                if user:
                    user.status = UserStatus.OFFLINE
                if self._on_user_offline:
                    self._on_user_offline(user_id)

    def is_online(self, user_id: str) -> bool:
        return user_id in self._connections and len(self._connections[user_id]) > 0

    def get_user_connections(self, user_id: str) -> List[WS]:
        return list(self._connections.get(user_id, set()))

    def record_ping(self, ws: WS):
        self._last_ping[ws] = int(time.time())
        user_id = self._ws_to_user.get(ws)
        if user_id:
            auth = get_auth_service()
            user = auth.get_user(user_id)
            if user:
                user.last_active = int(time.time() * 1000)

    def check_stale(self, timeout: int = 60) -> List[WS]:
        now = int(time.time())
        stale = []
        for ws, last in list(self._last_ping.items()):
            if now - last > timeout:
                stale.append(ws)
        return stale

    async def send_to_user(self, user_id: str, message: Dict[str, Any]):
        for ws in self.get_user_connections(user_id):
            try:
                await ws.send_json(message)
            except Exception:
                pass

    async def broadcast_to_users(
        self, user_ids: List[str], message: Dict[str, Any], exclude: Optional[Set[str]] = None
    ):
        exclude = exclude or set()
        sent = set()
        for uid in user_ids:
            if uid in exclude or uid in sent:
                continue
            sent.add(uid)
            await self.send_to_user(uid, message)

    async def send_error(self, ws: WS, code: int, msg: str):
        try:
            await ws.send_json({"type": "error", "code": code, "msg": msg})
        except Exception:
            pass


_connection_manager: Optional[ConnectionManager] = None


def get_connection_manager() -> ConnectionManager:
    global _connection_manager
    if _connection_manager is None:
        _connection_manager = ConnectionManager()
    return _connection_manager
