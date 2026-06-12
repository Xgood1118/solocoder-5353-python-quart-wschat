from __future__ import annotations

import os
import json
import time
from datetime import datetime
from typing import Dict, List, Optional, Tuple, Any

from .models import Message
from .storage import JsonStorage
from .utils import next_id


MESSAGES_DIR = os.path.join("data", "messages")
ARCHIVE_THRESHOLD = 1000
ARCHIVE_KEEP = 500


class HistoryStore:
    def __init__(self):
        os.makedirs(MESSAGES_DIR, exist_ok=True)
        self._messages: Dict[str, List[Message]] = {}
        self._msg_index: Dict[str, Dict[str, int]] = {}
        self._storages: Dict[str, JsonStorage] = {}
        self._load_all()

    def _room_file(self, room_id: str) -> str:
        return os.path.join(MESSAGES_DIR, f"{room_id}.json")

    def _get_storage(self, room_id: str) -> JsonStorage:
        if room_id not in self._storages:
            self._storages[room_id] = JsonStorage(self._room_file(room_id), [])
        return self._storages[room_id]

    def _load_all(self):
        if not os.path.exists(MESSAGES_DIR):
            return
        room_files: Dict[str, List[str]] = {}
        for fname in os.listdir(MESSAGES_DIR):
            if not fname.endswith(".json"):
                continue
            parts = fname[:-5].split(".")
            room_id = parts[0]
            room_files.setdefault(room_id, []).append(fname)
        for room_id, files in room_files.items():
            files.sort()
            self._load_room(room_id, files)

    def _read_json_file(self, path: str) -> List[Dict[str, Any]]:
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            return []

    def _load_room(self, room_id: str, files: List[str]):
        all_messages: List[Message] = []
        for fname in files:
            path = os.path.join(MESSAGES_DIR, fname)
            data = self._read_json_file(path)
            for item in data:
                try:
                    all_messages.append(Message.from_dict(item))
                except Exception:
                    continue
        all_messages.sort(key=lambda m: m.id)
        self._messages[room_id] = all_messages
        self._msg_index[room_id] = {
            msg.id: idx for idx, msg in enumerate(all_messages)
        }
        if files and files[-1] == f"{room_id}.json":
            storage = self._get_storage(room_id)
            storage.load()

    async def _save_room(self, room_id: str):
        messages = self._messages.get(room_id, [])
        data = [m.to_dict() for m in messages]
        storage = self._get_storage(room_id)
        storage.set(data)
        await storage.flush()
        if len(messages) > ARCHIVE_THRESHOLD:
            await self._archive_room(room_id)

    async def _archive_room(self, room_id: str):
        messages = self._messages.get(room_id, [])
        if len(messages) <= ARCHIVE_THRESHOLD:
            return
        to_archive = messages[: len(messages) - ARCHIVE_KEEP]
        remaining = messages[len(messages) - ARCHIVE_KEEP :]
        date_str = datetime.now().strftime("%Y%m%d")
        archive_path = os.path.join(MESSAGES_DIR, f"{room_id}.{date_str}.json")
        try:
            with open(archive_path, "w", encoding="utf-8") as f:
                json.dump([m.to_dict() for m in to_archive], f, ensure_ascii=False, indent=2)
        except IOError:
            return
        self._messages[room_id] = remaining
        self._msg_index[room_id] = {
            msg.id: idx for idx, msg in enumerate(remaining)
        }
        storage = self._get_storage(room_id)
        storage.set([m.to_dict() for m in remaining])
        await storage.flush()

    async def append(self, room_id: str, message: Message):
        if room_id not in self._messages:
            self._messages[room_id] = []
            self._msg_index[room_id] = {}
        messages = self._messages[room_id]
        idx = len(messages)
        messages.append(message)
        self._msg_index[room_id][message.id] = idx
        await self._save_room(room_id)

    def get_messages(
        self, room_id: str, before: Optional[str] = None, limit: int = 50
    ) -> Tuple[List[Message], bool]:
        limit = min(max(1, limit), 200)
        messages = self._messages.get(room_id, [])
        if not messages:
            return [], False
        if before is None:
            end = len(messages)
        else:
            idx = self._msg_index.get(room_id, {}).get(before)
            if idx is None:
                return [], False
            end = idx
        start = max(0, end - limit)
        page = list(reversed(messages[start:end]))
        has_more = start > 0
        return page, has_more

    def get_message(self, room_id: str, message_id: str) -> Optional[Message]:
        idx = self._msg_index.get(room_id, {}).get(message_id)
        if idx is None:
            return None
        return self._messages[room_id][idx]


_history_store: Optional[HistoryStore] = None


def get_history_store() -> HistoryStore:
    global _history_store
    if _history_store is None:
        _history_store = HistoryStore()
    return _history_store
