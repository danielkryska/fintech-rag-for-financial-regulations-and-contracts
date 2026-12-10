"""Streaming placeholder re-hydration.

The model only sees placeholders. A placeholder can be split across stream
chunks, so text from ``<`` is held back until ``>`` arrives (or the buffer
exceeds a bound). Known keys are replaced with their resolved value; unknown
keys are emitted unchanged and counted.
"""

from __future__ import annotations

from collections.abc import Mapping

MAX_PLACEHOLDER_CHARS = 128


class Rehydrator:
    def __init__(self, values: Mapping[str, str]) -> None:
        self._values = dict(values)
        self._buffer = ""
        self.substitutions = 0
        self.unknown = 0

    def feed(self, text: str) -> str:
        self._buffer += text
        parts: list[str] = []
        while True:
            start = self._buffer.find("<")
            if start == -1:
                parts.append(self._buffer)
                self._buffer = ""
                break
            parts.append(self._buffer[:start])
            self._buffer = self._buffer[start:]
            end = self._buffer.find(">")
            if end == -1:
                if len(self._buffer) > MAX_PLACEHOLDER_CHARS:
                    parts.append(self._buffer)
                    self._buffer = ""
                break
            token = self._buffer[: end + 1]
            value = self._values.get(token)
            if value is None:
                parts.append(token)
                self.unknown += 1
            else:
                parts.append(value)
                self.substitutions += 1
            self._buffer = self._buffer[end + 1 :]
        return "".join(parts)

    def flush(self) -> str:
        remaining = self._buffer
        self._buffer = ""
        return remaining
