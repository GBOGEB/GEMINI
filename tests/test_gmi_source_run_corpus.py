"""Packages written by the real #41 and #40 code, plus stale-head and replay cases (issue #44).

These tests record current behaviour. They do not select W-01 or R-01, which stay with the owner.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest
import yaml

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


def test_superseded_replay_conflicts_once_the_newer_version_is_on_head(repo: Path, inbox: Path) -> None:  # noqa: F811
    base, blob, _, after_b = _run_a_then_b(repo, inbox)
    _commit(repo, {"README.md": README + b"B\n"}, "newer version merged")
    _send(inbox, base, blob, b"A\n")
    receipt = broker_workspace(inbox, repo, REPO_NAME, prior_ledger=after_b)
    row = _only(receipt)
    assert row["broker_verdict"] == "REJECT" and row["concurrency"] == "CONFLICT" and row["plan"] is None
    assert receipt["updated_ledger"] == after_b


def test_known_gap_superseded_package_is_planned_again_before_merge(repo: Path, inbox: Path) -> None:  # noqa: F811
    """Known gap, input to R-01: the ledger keeps only the latest digest per session.

    A, then B, then the old A again: A comes back as CHANGED and gets a plan that supersedes B.
    When R-01 is decided and enforced, this test must change with the broker.
    """
    base, blob, after_a, after_b = _run_a_then_b(repo, inbox)
    _send(inbox, base, blob, b"A\n")
    receipt = broker_workspace(inbox, repo, REPO_NAME, prior_ledger=after_b)
    row = _only(receipt)
    assert RECEIPT["changed_replay_owner_decision"] == "PENDING"
    assert row["manifest_digest"] == after_a["sessions"]["GMI-REPLAY"]["manifest_digest"]
    assert row["idempotency_state"] == "CHANGED" and row["action"] == "PLAN"
    newer = after_b["sessions"]["GMI-REPLAY"]["manifest_digest"]
    assert row["plan"]["supersedes_manifest_digest"] == newer
    assert row["plan"]["draft"] is True and receipt["pushed"] is False
