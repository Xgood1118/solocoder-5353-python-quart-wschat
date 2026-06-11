from __future__ import annotations

import json
import os
import time
import asyncio
from typing import Any, Callable


class JsonStorage:
    def __init__(self, file_path: str, default_data: Any):
        self._file_path = file_path
        self._data = default_data
        self._dirty = False
        self._write_count = 0
        self._last_flush = time.time()
        self._lock = asyncio.Lock()
        self._flush_interval = 30
        self._flush_threshold = 100
        os.makedirs(os.path.dirname(file_path), exist_ok=True)

    def load(self) -> Any:
        if os.path.exists(self._file_path):
            try:
                with open(self._file_path, "r", encoding="utf-8") as f:
                    self._data = json.load(f)
            except (json.JSONDecodeError, IOError):
                pass
        return self._data

    def get(self) -> Any:
        return self._data

    def set(self, data: Any):
        self._data = data
        self._mark_dirty()

    def _mark_dirty(self):
        self._dirty = True
        self._write_count += 1
        now = time.time()
        if (
            self._write_count >= self._flush_threshold
            or (now - self._last_flush) >= self._flush_interval
        ):
            asyncio.ensure_future(self.flush())

    async def flush(self):
        async with self._lock:
            if not self._dirty:
                return
            try:
                tmp_path = self._file_path + ".tmp"
                with open(tmp_path, "w", encoding="utf-8") as f:
                    json.dump(self._data, f, ensure_ascii=False, indent=2)
                os.replace(tmp_path, self._file_path)
                self._dirty = False
                self._write_count = 0
                self._last_flush = time.time()
            except IOError:
                pass

    async def force_flush(self):
        self._dirty = True
        await self.flush()
