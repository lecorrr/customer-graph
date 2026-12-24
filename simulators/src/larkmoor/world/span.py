"""The time the world covers. The simulators start at ``NOW`` and can be moved on to ``CLOSING``."""

from datetime import UTC, datetime

OPENING = datetime(2024, 1, 8, tzinfo=UTC)
NOW = datetime(2026, 12, 14, 6, tzinfo=UTC)
CLOSING = datetime(2027, 1, 31, tzinfo=UTC)
