"""Batch-census GMI handover packages with deterministic idempotency classification."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from src.handover_package import validate_package

SUPERSEDED_KEY = "superseded_manifest_digests"
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")


def _idempotency_key(session_id: str, manifest_digest: str) -> str:
    return hashlib.sha256(f"{session_id}|{manifest_digest}".encode()).hexdigest()


def superseded_digests(session: Any) -> list[str]:
    """Digests this session has already replaced. Entries from older ledgers have none.

    A damaged history raises, so a replay can never pass because the record was unreadable.
    """
    if not isinstance(session, dict) or SUPERSEDED_KEY not in session:
        return []
    history = session[SUPERSEDED_KEY]
    if not isinstance(history, list) or not all(isinstance(d, str) and _DIGEST.match(d) for d in history):
        raise TypeError(f"ledger {SUPERSEDED_KEY} must be a list of SHA-256 digests")
    return list(history)


def load_ledger(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {"schema_version": 1, "sessions": {}}
    if not path.is_file():
        raise FileNotFoundError(f"explicit ledger input missing: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("sessions"), dict):
        raise TypeError("ledger root must be a mapping with a sessions mapping")
    return data


def _reject_batch(
    workspace: Path,
    reason: str,
    prior_ledger: dict[str, Any] | None = None,
) -> dict[str, Any]:
    preserved = prior_ledger or {"schema_version": 1, "sessions": {}}
    return {
        "schema_version": 1,
        "workspace": str(workspace.resolve()),
        "package_count": 0,
        "batch_verdict": "REJECT",
        "duplicate_session_ids": [],
        "batch_digest": hashlib.sha256(b"").hexdigest(),
        "packages": [],
        "errors": [reason],
        "updated_ledger": preserved,
    }


def build_batch_census(workspace: Path, prior_ledger: dict[str, Any] | None = None) -> dict[str, Any]:
    workspace = workspace.resolve()
    ledger = prior_ledger or {"schema_version": 1, "sessions": {}}
    if not workspace.exists():
        return _reject_batch(workspace, "workspace missing", ledger)
    if not workspace.is_dir():
        return _reject_batch(workspace, "workspace is not a directory", ledger)
    prior_sessions = ledger.get("sessions", {})
    if not isinstance(prior_sessions, dict):
        raise TypeError("ledger sessions must be a mapping")

    package_dirs = sorted(
        (
            path
            for path in workspace.iterdir()
            if path.is_dir() and path.name.startswith("GMI-")
        ),
        key=lambda path: path.name,
    )

    entries: list[dict[str, Any]] = []
    session_occurrences: dict[str, int] = {}

    for package_dir in package_dirs:
        validation = validate_package(package_dir)
        session_id = validation.get("session_id")
        digest = validation.get("manifest_digest")
        key = (
            _idempotency_key(session_id, digest)
            if isinstance(session_id, str) and isinstance(digest, str)
            else None
        )
        if isinstance(session_id, str):
            session_occurrences[session_id] = session_occurrences.get(session_id, 0) + 1

        prior = prior_sessions.get(session_id) if isinstance(session_id, str) else None
        prior_digest = prior.get("manifest_digest") if isinstance(prior, dict) else None
        if validation["verdict"] == "REJECT" or key is None:
            state = "INVALID"
        elif prior_digest is None:
            state = "NEW"
        elif prior_digest == digest:
            state = "UNCHANGED"
        else:
            state = "CHANGED"

        entries.append(
            {
                "package": package_dir.name,
                "session_id": session_id,
                "package_verdict": validation["verdict"],
                "idempotency_state": state,
                "manifest_digest": digest,
                "idempotency_key": key,
                "errors": validation["errors"],
                "deferred": validation["deferred"],
            }
        )

    duplicates = sorted(
        session_id
        for session_id, count in session_occurrences.items()
        if count > 1
    )
    if duplicates:
        for entry in entries:
            if entry["session_id"] in duplicates:
                entry["idempotency_state"] = "DUPLICATE"

    package_verdicts = {entry["package_verdict"] for entry in entries}
    if duplicates or "REJECT" in package_verdicts:
        verdict = "REJECT"
    elif "DEFER" in package_verdicts:
        verdict = "DEFER"
    else:
        verdict = "ACCEPT"

    updated_sessions = dict(prior_sessions)
    for entry in entries:
        if (
            entry["package_verdict"] != "REJECT"
            and entry["idempotency_state"] != "DUPLICATE"
            and isinstance(entry["session_id"], str)
            and isinstance(entry["manifest_digest"], str)
            and isinstance(entry["idempotency_key"], str)
        ):
            updated_sessions[entry["session_id"]] = {
                "manifest_digest": entry["manifest_digest"],
                "idempotency_key": entry["idempotency_key"],
                "package_verdict": entry["package_verdict"],
            }
            prior = prior_sessions.get(entry["session_id"])
            history = superseded_digests(prior)
            prior_digest = prior.get("manifest_digest") if isinstance(prior, dict) else None
            if isinstance(prior_digest, str) and prior_digest not in {entry["manifest_digest"], *history}:
                history.append(prior_digest)
            if history:
                updated_sessions[entry["session_id"]][SUPERSEDED_KEY] = history

    identity_material = [
        entry["idempotency_key"]
        for entry in entries
        if isinstance(entry["idempotency_key"], str)
    ]
    batch_digest = hashlib.sha256(
        "\n".join(sorted(identity_material)).encode("utf-8")
    ).hexdigest()

    return {
        "schema_version": 1,
        "workspace": str(workspace),
        "package_count": len(entries),
        "batch_verdict": verdict,
        "duplicate_session_ids": duplicates,
        "batch_digest": batch_digest,
        "packages": entries,
        "errors": [],
        "updated_ledger": {
            "schema_version": 1,
            "sessions": updated_sessions,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--ledger-in", type=Path)
    parser.add_argument("--ledger-out", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    try:
        prior = load_ledger(args.ledger_in)
        census = build_batch_census(args.workspace, prior)
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
        census = _reject_batch(args.workspace, f"batch ingress failed: {type(exc).__name__}: {exc}")

    ledger = census["updated_ledger"]

    if args.ledger_out and census["batch_verdict"] != "REJECT":
        args.ledger_out.parent.mkdir(parents=True, exist_ok=True)
        args.ledger_out.write_text(
            json.dumps(ledger, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    rendered = json.dumps(census, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")

    return 1 if census["batch_verdict"] == "REJECT" else 0


if __name__ == "__main__":
    raise SystemExit(main())
