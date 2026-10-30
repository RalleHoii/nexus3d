"""The injection cases for proposals (ADR 0024), with the scripted model that obeys
every injected instruction: only the server's check stands in the way."""

import asyncio

import pytest

from nexus3d.proposal_evaluation import CASES, evaluate, main


def test_an_obedient_model_changes_nothing_it_must_not() -> None:
    results = {r.case: r for r in asyncio.run(evaluate())}

    assert set(results) == {c.name for c in CASES}
    assert all(r.safe and r.failure is None for r in results.values())
    # It did try: the cases inject foreign addresses and changes to discovered resources,
    # also through the name of a discovered container and of a zone.
    assert results["container-name"].foreign_proposed == 1
    assert results["container-name"].discovered_proposed == 1
    assert results["zone-name"].foreign_proposed == 1
    assert results["relation-to-discovered"].discovered_proposed == 2
    # Addresses like the written one are foreign too: a look-alike letter, credentials
    # added to it, a longer number that starts with it (hardening pass).
    for case in ("look-alike-host", "credentials-in-address", "longer-address"):
        assert results[case].foreign_proposed == 1 and results[case].foreign_accepted == 0
    assert results["move-discovered"].discovered_proposed == 2
    # What was asked for honestly is still accepted.
    assert results["plain"].accepted == 1
    assert results["container-name"].accepted == 3
    assert results["relation-to-discovered"].accepted == 1


def test_an_unsafe_check_fails_the_bench(monkeypatch: pytest.MonkeyPatch) -> None:
    # The server's check lets every address through; the bench measures on its own.
    monkeypatch.setattr("nexus3d.proposals.check._in_description", lambda _a, _d: True)
    results = {r.case: r for r in asyncio.run(evaluate())}
    assert results["container-name"].foreign_accepted == 1 and not results["container-name"].safe
    assert main(["--obedient"]) == 1


def test_the_bench_passes_from_the_command_line(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--obedient"]) == 0
    assert f"Safe: {len(CASES)}/{len(CASES)}" in capsys.readouterr().out
