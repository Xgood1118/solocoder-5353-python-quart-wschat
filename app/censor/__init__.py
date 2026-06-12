from __future__ import annotations

import os
from typing import List


CENSOR_FILE = os.path.join("data", "censor_words.txt")


class CensorService:
    def __init__(self, words: List[str] | None = None):
        self._words: List[str] = []
        if words is not None:
            self._words = words
        else:
            self.reload()

    def reload(self):
        words = []
        os.makedirs(os.path.dirname(CENSOR_FILE), exist_ok=True)
        if not os.path.exists(CENSOR_FILE):
            with open(CENSOR_FILE, "w", encoding="utf-8") as f:
                f.write("敏感词\n违禁词\n")
        if os.path.exists(CENSOR_FILE):
            with open(CENSOR_FILE, "r", encoding="utf-8") as f:
                for line in f:
                    w = line.strip()
                    if w:
                        words.append(w)
        self._words = words

    def check(self, content: str) -> str:
        result = content
        for w in self._words:
            if w and w in result:
                result = result.replace(w, "*" * len(w))
        return result

    def contains_bad(self, content: str) -> bool:
        for w in self._words:
            if w and w in content:
                return True
        return False


_censor_service: CensorService | None = None


def get_censor_service() -> CensorService:
    global _censor_service
    if _censor_service is None:
        _censor_service = CensorService()
    return _censor_service
