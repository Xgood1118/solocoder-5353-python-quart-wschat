from __future__ import annotations

import time
import threading
import os


EPOCH = 1704067200000

TIMESTAMP_BITS = 41
MACHINE_ID_BITS = 10
SEQUENCE_BITS = 12

MAX_MACHINE_ID = (1 << MACHINE_ID_BITS) - 1
MAX_SEQUENCE = (1 << SEQUENCE_BITS) - 1


class Snowflake:
    def __init__(self, machine_id: int | None = None):
        if machine_id is None:
            machine_id = int(os.environ.get("MACHINE_ID", "1"))
        if not (0 <= machine_id <= MAX_MACHINE_ID):
            raise ValueError(f"machine_id must be between 0 and {MAX_MACHINE_ID}")
        self._machine_id = machine_id
        self._sequence = 0
        self._last_timestamp = 0
        self._lock = threading.Lock()

    def _current_timestamp(self) -> int:
        return int(time.time() * 1000)

    def _wait_next_millis(self, last_ts: int) -> int:
        ts = self._current_timestamp()
        while ts <= last_ts:
            ts = self._current_timestamp()
        return ts

    def generate(self) -> str:
        with self._lock:
            ts = self._current_timestamp()
            if ts < self._last_timestamp:
                raise RuntimeError("Clock moved backwards")
            if ts == self._last_timestamp:
                self._sequence = (self._sequence + 1) & MAX_SEQUENCE
                if self._sequence == 0:
                    ts = self._wait_next_millis(self._last_timestamp)
            else:
                self._sequence = 0
            self._last_timestamp = ts
            sid = (
                ((ts - EPOCH) << (MACHINE_ID_BITS + SEQUENCE_BITS))
                | (self._machine_id << SEQUENCE_BITS)
                | self._sequence
            )
            return str(sid)


_id_generator: Snowflake | None = None


def get_snowflake() -> Snowflake:
    global _id_generator
    if _id_generator is None:
        _id_generator = Snowflake()
    return _id_generator


def next_id() -> str:
    return get_snowflake().generate()
