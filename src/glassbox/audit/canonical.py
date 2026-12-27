"""The one byte form of an event, which its hash is computed from.

Changing anything here breaks every chain written before.
"""

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from uuid import UUID


def canonical_bytes(content: Mapping[str, object]) -> bytes:
    """Return JSON with sorted keys, no spaces, ASCII only, and one spelling for every value.

    Content that was stored as JSON and read again has the same form as the original, so that
    a payload can be compared with its hash later.
    """
    plain = _plain(content)
    return json.dumps(plain, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _plain(value: object) -> object:
    match value:
        case None | bool() | int() | str():
            return value
        case float():
            # 12000 and 12000.0 are the same number, and JSON does not promise to keep the point.
            return int(value) if value.is_integer() else value
        case datetime():
            if value.tzinfo is None:
                raise ValueError("a time in an audit event needs a time zone")
            return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        case UUID():
            return str(value)
        case list() | tuple():
            return [_plain(item) for item in value]
        case Mapping():
            if not all(isinstance(key, str) for key in value):
                raise TypeError("an audit event can only have text as keys")
            return {key: _plain(item) for key, item in value.items()}
    # Without the value, which may be personal
    raise TypeError(f"an audit event cannot hold a {type(value).__name__}")
