"""An event has exactly one byte form, however its content was put together."""

import json
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from hypothesis import given
from hypothesis import strategies as st

from glassbox.audit.canonical import canonical_bytes
from glassbox.domain import Lane

NOON = datetime(2027, 1, 1, 12, tzinfo=UTC)

contents = st.dictionaries(
    st.text(),
    st.recursive(
        st.none()
        | st.booleans()
        | st.integers()
        | st.floats(allow_nan=False, allow_infinity=False)
        # JSON in UTF-8 cannot carry half of a surrogate pair.
        | st.text(st.characters(exclude_categories=["Cs"])),
        lambda inner: st.lists(inner) | st.dictionaries(st.text(), inner),
        max_leaves=8,
    ),
    max_size=5,
)


def test_exact_form() -> None:
    content = {"b": [1.5, 2.0, True, None], "a": {"z": "ü", "y": Lane.BORDERLINE}, "at": NOON}

    assert canonical_bytes(content) == (
        rb'{"a":{"y":"borderline","z":"\u00fc"},"at":"2027-01-01T12:00:00.000000Z",'
        rb'"b":[1.5,2,true,null]}'
    )


@given(contents)
def test_key_order_does_not_matter(content: dict[str, Any]) -> None:
    assert canonical_bytes(dict(reversed(content.items()))) == canonical_bytes(content)


@given(contents)
def test_content_that_was_stored_as_json_keeps_its_form(content: dict[str, Any]) -> None:
    assert canonical_bytes(json.loads(json.dumps(content))) == canonical_bytes(content)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        (12_000, 12_000.0),
        (0.0, -0.0),
        (NOON, NOON.astimezone(timezone(timedelta(hours=2)))),
        (UUID(int=1), str(UUID(int=1))),
        ((1, 2), [1, 2]),
    ],
)
def test_equal_values_have_the_same_form(one: object, other: object) -> None:
    assert canonical_bytes({"value": one}) == canonical_bytes({"value": other})


@pytest.mark.parametrize(
    ("one", "other"), [(1, True), (0, None), (1, "1"), (0.1, 0.10000000000000002)]
)
def test_different_values_have_different_forms(one: object, other: object) -> None:
    assert canonical_bytes({"value": one}) != canonical_bytes({"value": other})


@pytest.mark.parametrize(
    "value",
    [
        float("nan"),
        float("inf"),
        datetime(2027, 1, 1),
        Decimal("1.5"),
        {1, 2},
        b"secret",
        {1: "secret"},
    ],
)
def test_value_without_a_fixed_form_is_refused(value: object) -> None:
    with pytest.raises((TypeError, ValueError)) as caught:
        canonical_bytes({"value": value})

    assert "secret" not in str(caught.value)
