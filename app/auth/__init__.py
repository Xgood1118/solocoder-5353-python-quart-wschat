import os
import time
from typing import Dict, Tuple, Optional

import jwt
from quart import request, websocket
from functools import wraps

from ..models import User


JWT_SECRET = os.environ.get("JWT_SECRET", "dev-secret-change-me")
JWT_ALGORITHM = "HS256"
TOKEN_EXPIRE_SECONDS = 30 * 60


class AuthService:
    def __init__(self):
        self._sessions: Dict[str, Tuple[str, int]] = {}
        self._users: Dict[str, User] = {}

    def _clean_expired(self):
        now = int(time.time())
        expired = [t for t, (_, exp) in self._sessions.items() if exp <= now]
        for t in expired:
            self._sessions.pop(t, None)

    def login(self, user_id: str, password: str) -> Optional[str]:
        if not user_id or not password:
            return None
        self._clean_expired()
        now = int(time.time())
        payload = {
            "user_id": user_id,
            "exp": now + TOKEN_EXPIRE_SECONDS,
        }
        token = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)
        expire_at = now + TOKEN_EXPIRE_SECONDS
        self._sessions[token] = (user_id, expire_at)
        if user_id not in self._users:
            self._users[user_id] = User(
                id=user_id,
                nickname=f"用户{user_id}",
            )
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

    def get_or_create_user(self, user_id: str, nickname: str | None = None) -> User:
        if user_id in self._users:
            u = self._users[user_id]
            if nickname:
                u.nickname = nickname
            return u
        u = User(id=user_id, nickname=nickname or f"用户{user_id}")
        self._users[user_id] = u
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
        from quart import request, jsonify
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
