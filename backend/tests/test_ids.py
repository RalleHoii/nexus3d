from nexus3d.domain.ids import uuid7


def test_uuid7_has_version_and_variant() -> None:
    value = uuid7()

    assert value.version == 7
    assert value.variant == "specified in RFC 4122"


def test_uuid7_sorts_by_timestamp() -> None:
    earlier, later = uuid7(1_700_000_000_000), uuid7(1_700_000_000_001)

    assert earlier < later


def test_uuid7_is_monotonic_within_a_millisecond() -> None:
    ids = [uuid7() for _ in range(2000)]  # far more than one per millisecond

    assert ids == sorted(ids)
    assert len(set(ids)) == len(ids)
