"""Packages written by the real #41 and #40 code, plus stale-head and replay cases (issue #44).

They enforce the owner decisions of 2026-12-25: W-01 rejects the #41 wire, R-01 rejects superseded replays.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest
import yaml

from src.handover_batch import SUPERSEDED_KEY, build_batch_census
from src.handover_package import canonical_manifest_digest
from src.proposal_broker import BrokerError, broker_workspace, parse_profile
from tests.test_proposal_broker import (  # noqa: F401  (fixtures)
    README,
    REPO_NAME,
    _blob,
    _commit,
    _git,
    _only,
    _proposal,
    inbox,
    repo,
    work,
)

CORPUS = Path(__file__).resolve().parent / "fixtures" / "gmi_wire" / "source_run"
RECEIPT = json.loads((CORPUS / "SOURCE_RUN_RECEIPT.json").read_text(encoding="utf-8"))
NAME = "GMI-TEST-PROPOSAL"


def _manifest(pr: str) -> dict:
    return yaml.safe_load((CORPUS / pr / NAME / "MANIFEST" / "manifest.yaml").read_text(encoding="utf-8"))


@pytest.mark.parametrize("pr", ["pr40", "pr41"])
def test_bytes_and_digest_match_the_source_run(pr: str) -> None:
    pinned = RECEIPT["packages"][pr]
    actual = {
        path.relative_to(CORPUS / pr).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in (CORPUS / pr).rglob("*") if path.is_file()
    }
    assert actual == pinned["files"]
    manifest = _manifest(pr)
    assert canonical_manifest_digest(manifest) == pinned["manifest_digest"]
    round_trip = yaml.safe_load(yaml.safe_dump(manifest, sort_keys=True))
    assert canonical_manifest_digest(round_trip) == pinned["manifest_digest"]


def test_pr41_package_accepted_at_source_is_rejected_now(repo: Path, inbox: Path) -> None:  # noqa: F811
    assert RECEIPT["packages"]["pr41"]["verdict_at_source"] == "CLEAN"
    shutil.copytree(CORPUS / "pr41" / NAME, inbox / NAME)
    receipt = broker_workspace(inbox, repo, REPO_NAME)
    row = _only(receipt)
    assert receipt["broker_verdict"] == "REJECT" and row["plan"] is None and row["patch"] == b""
    assert row["reasons"][0].startswith("AMBIGUOUS_LEGACY_PROFILE")
    assert receipt["updated_ledger"]["sessions"] == {}


def test_pr40_package_still_parses_and_a_mixed_one_does_not() -> None:
    package = CORPUS / "pr40" / NAME
    assert parse_profile(_manifest("pr40"), package)["repo"] == REPO_NAME
    mixed = {**_manifest("pr40"), "proposal_profile": _manifest("pr41")["proposal_profile"]}
    with pytest.raises(BrokerError) as exc:
        parse_profile(mixed, package)
    assert exc.value.code == "AMBIGUOUS_LEGACY_PROFILE"


def _send(inbox: Path, base: str, blob: str, body: bytes) -> None:  # noqa: F811
    shutil.rmtree(inbox / "GMI-REPLAY", ignore_errors=True)
    _proposal(inbox, "GMI-REPLAY", base, [("README.md", blob, "replace", README + body)])


def _run_a_then_b(repo: Path, inbox: Path) -> tuple[str, str, dict, dict]:  # noqa: F811
    base = _git(repo, "rev-parse", "HEAD")
    blob = _blob(repo, base, "README.md")
    _send(inbox, base, blob, b"A\n")
    after_a = broker_workspace(inbox, repo, REPO_NAME)["updated_ledger"]
    _send(inbox, base, blob, b"B\n")
    after_b = broker_workspace(inbox, repo, REPO_NAME, prior_ledger=after_a)["updated_ledger"]
    return base, blob, after_a, after_b


def test_resending_the_latest_package_twice_never_plans_again(repo: Path, inbox: Path) -> None:  # noqa: F811
    *_, after_b = _run_a_then_b(repo, inbox)
    for _ in range(2):
        receipt = broker_workspace(inbox, repo, REPO_NAME, prior_ledger=after_b)
        assert _only(receipt)["action"] == "SKIP" and _only(receipt)["plan"] is None
        assert receipt["updated_ledger"] == after_b


def test_superseded_replay_is_rejected_after_merge_even_with_an_old_ledger(repo: Path, inbox: Path) -> None:  # noqa: F811
    base, blob, _, after_b = _run_a_then_b(repo, inbox)
    _commit(repo, {"README.md": README + b"B\n"}, "newer version merged")
    _send(inbox, base, blob, b"A\n")
    row = _only(broker_workspace(inbox, repo, REPO_NAME, prior_ledger=after_b))
    assert row["reasons"][0].startswith("SUPERSEDED_REPLAY") and row["plan"] is None
    # A ledger written before the history existed cannot name the replay; the merge check still stops it.
    del after_b["sessions"]["GMI-REPLAY"][SUPERSEDED_KEY]
    receipt = broker_workspace(inbox, repo, REPO_NAME, prior_ledger=after_b)
    row = _only(receipt)
    assert row["broker_verdict"] == "REJECT" and row["concurrency"] == "CONFLICT" and row["plan"] is None
    assert receipt["updated_ledger"] == after_b


def test_superseded_package_is_rejected_before_merge_too(repo: Path, inbox: Path) -> None:  # noqa: F811
    """Owner decision R-01: A, then B, then the old A again is a replay, not a new revision."""
    base, blob, after_a, after_b = _run_a_then_b(repo, inbox)
    old = after_a["sessions"]["GMI-REPLAY"]["manifest_digest"]
    assert after_b["sessions"]["GMI-REPLAY"][SUPERSEDED_KEY] == [old]
    _send(inbox, base, blob, b"A\n")
    for _ in range(2):
        receipt = broker_workspace(inbox, repo, REPO_NAME, prior_ledger=after_b)
        row = _only(receipt)
        assert receipt["broker_verdict"] == "REJECT" and row["action"] == "REJECT"
        assert row["manifest_digest"] == old and row["plan"] is None and row["patch"] == b""
        assert row["reasons"][0].startswith("SUPERSEDED_REPLAY")
        assert receipt["updated_ledger"] == after_b


def test_every_earlier_version_stays_rejected_and_a_new_one_still_plans(repo: Path, inbox: Path) -> None:  # noqa: F811
    base, blob, _, ledger = _run_a_then_b(repo, inbox)
    _send(inbox, base, blob, b"C\n")
    third = broker_workspace(inbox, repo, REPO_NAME, prior_ledger=ledger)
    assert _only(third)["action"] == "PLAN"
    ledger = json.loads(json.dumps(third["updated_ledger"]))
    assert len(ledger["sessions"]["GMI-REPLAY"][SUPERSEDED_KEY]) == 2
    for body in (b"A\n", b"B\n"):
        _send(inbox, base, blob, body)
        row = _only(broker_workspace(inbox, repo, REPO_NAME, prior_ledger=ledger))
        assert row["reasons"][0].startswith("SUPERSEDED_REPLAY")


def test_batch_census_keeps_the_history(repo: Path, inbox: Path) -> None:  # noqa: F811
    *_, after_b = _run_a_then_b(repo, inbox)
    assert build_batch_census(inbox, after_b)["updated_ledger"] == after_b


@pytest.mark.parametrize("damaged", [None, "x", ["short"], [1]])
def test_damaged_history_stops_the_run(repo: Path, inbox: Path, damaged: object) -> None:  # noqa: F811
    *_, after_b = _run_a_then_b(repo, inbox)
    after_b["sessions"]["GMI-REPLAY"][SUPERSEDED_KEY] = damaged
    with pytest.raises(TypeError):
        broker_workspace(inbox, repo, REPO_NAME, prior_ledger=after_b)


def test_owner_decisions_are_recorded() -> None:
    assert RECEIPT["owner_decisions"] == {
        "date": "2026-12-25", "W-01": "REJECT_PR41_WIRE_PERMANENTLY", "R-01": "REJECT_SUPERSEDED_REPLAY"}
    assert RECEIPT["authority_transfer"] is False
