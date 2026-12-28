"""Rate-Limit für den MCP-Endpunkt: Token-Bucket je Client-Adresse im Speicher (D7).

Die Prüfung läuft vor der Token-Prüfung, damit auch das Raten von Tokens gebremst wird. Ein
Neustart setzt die Zähler zurück; höchstens `MAX_ENTRIES` Adressen werden vorgehalten, die
am längsten nicht genutzten werden verdrängt.
"""

from __future__ import annotations

import math
import time
from collections import OrderedDict
from collections.abc import Callable

MAX_ENTRIES = 10_000


class TokenBucketLimiter:
    """Je Schlüssel ein Eimer mit `burst` Plätzen, der mit `per_minute` je Minute nachfüllt."""

    def __init__(
        self,
        per_minute: int,
        burst: int,
        *,
        clock: Callable[[], float] = time.monotonic,
        max_entries: int = MAX_ENTRIES,
    ) -> None:
        self.per_minute = max(1, per_minute)
        self.burst = max(1, burst)
        self._rate = self.per_minute / 60.0  # Plätze je Sekunde
        self._clock = clock
        self._max = max_entries
        # Schlüssel -> (Füllstand, Zeitpunkt der letzten Berechnung); zuletzt genutzt hinten.
        self._buckets: OrderedDict[str, tuple[float, float]] = OrderedDict()

    def __len__(self) -> int:
        return len(self._buckets)

    def allow(self, key: str) -> bool:
        """Verbraucht einen Platz für `key`; `False`, wenn der Eimer leer ist."""
        now = self._clock()
        level, last = self._buckets.pop(key, (float(self.burst), now))
        level = min(float(self.burst), level + (now - last) * self._rate)
        allowed = level >= 1.0
        if allowed:
            level -= 1.0
        self._buckets[key] = (level, now)
        while len(self._buckets) > self._max:
            self._buckets.popitem(last=False)
        return allowed

    def retry_after(self) -> int:
        """Sekunden, bis wieder ein Platz frei ist (mindestens 1)."""
        return max(1, math.ceil(1.0 / self._rate))
