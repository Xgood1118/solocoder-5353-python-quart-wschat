from __future__ import annotations

import os
import time
import json
import hashlib
from typing import Dict, Tuple, Optional

import jwt
from quart import request, websocket
from functools import wraps

from ..models import User
from ..storage import JsonStorage


JWT_SECRET = os.environ.get("JWT_SECRET", "dev-secret-change-me")
JWT_ALGORITHM = "HS256"
TOKEN_EXPIRE_SECONDS = 30 * 60

USERS_FILE = os.path.join("data", "users.json")


def _hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


class AuthService:
    def __init__(self):
        self._sessions: Dict[str, Tuple[str, int]] = {}
        self._users: Dict[str, User] = {}
        self._passwords: Dict[str, str] = {}
        self._storage = JsonStorage(USERS_FILE, {})
        self._load()

    def _load(self):
        data = self._storage.load()
        for uid, item in data.items():
            self._users[uid] = User.from_dict(item["user"])
            self._passwords[uid] = item.get("password_hash", "")

    async def _save(self):
        data = {}
        for uid, user in self._users.items():
            data[uid] = {
                "user": user.to_dict(),
                "password_hash": self._passwords.get(uid, ""),
            }
        self._storage.set(data)
        await self._storage.flush()

    def _clean_expired(self):
        now = int(time.time())
        expired = [t for t, (_, exp) in self._sessions.items() if exp <= now]
        for t in expired:
            self._sessions.pop(t, None)

    async def login(self, user_id: str, password: str) -> Optional[str]:
        if not user_id or not password:
            return None
        self._clean_expired()
        password_hash = _hash_password(password)

        if user_id in self._passwords:
            if self._passwords[user_id] != password_hash:
                return None
        else:
            self._passwords[user_id] = password_hash
            if user_id not in self._users:
                self._users[user_id] = User(
                    id=user_id,
                    nickname=f"用户{user_id}",
                )
            await self._save()

        now = int(time.time())
        payload = {
            "user_id": user_id,
            "exp": now + TOKEN_EXPIRE_SECONDS,
        }
        token = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)
        expire_at = now + TOKEN_EXPIRE_SECONDS
        self._sessions[token] = (user_id, expire_at)
        return token

    def verify_token(self, token: str) -> Optional[str]:
        self._clean_expired()
        if token in self._sessions:
            user_id, _ = self._sessions[token]
            return user_id
        try:
            payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        except (jwt.ExpiredSignatureError, jwt.InvalidTokenError):
            return None
        user_id = payload.get("user_id")
        if user_id:
            self._sessions[token] = (user_id, payload["exp"])
        return user_id

    def get_user(self, user_id: str) -> Optional[User]:
        return self._users.get(user_id)

    async def update_user(self, user_id: str, nickname: str | None = None, avatar_url: str | None = None) -> Optional[User]:
        user = self._users.get(user_id)
        if not user:
            return None
        if nickname:
            user.nickname = nickname
        if avatar_url:
            user.avatar_url = avatar_url
        await self._save()
        return user

    def get_or_create_user(self, user_id: str, nickname: str | None = None) -> User:
        if user_id in self._users:
            u = self._users[user_id]
            if nickname:
                u.nickname = nickname
            return u
        u = User(id=user_id, nickname=nickname or f"用户{user_id}")
        self._users[user_id] = u
        if user_id not in self._passwords:
            self._passwords[user_id] = _hash_password("123456")
        import asyncio
        asyncio.ensure_future(self._save())
        return u


_auth_service: Optional[AuthService] = None


def get_auth_service() -> AuthService:
    global _auth_service
    if _auth_service is None:
        _auth_service = AuthService()
    return _auth_service


def require_auth(f):
    @wraps(f)
    async def decorated(*args, **kwargs):
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return {"code": 401, "msg": "未授权"}, 401
        token = auth_header[7:]
        user_id = get_auth_service().verify_token(token)
        if user_id:
            request.user_id = user_id
            return await f(*args, **kwargs)
        return {"code": 401, "msg": "token无效或已过期"}, 401
    return decorated


def get_ws_user_id() -> Optional[str]:
    token = websocket.args.get("token")
    if not token:
        return None
    return get_auth_service().verify_token(token)
