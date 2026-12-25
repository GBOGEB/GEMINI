# GM-I-C W2 historical wire corpus (P0007)

**Purpose:** an independent, reproducible synthetic fixture corpus derived from the source shape in [merged PR #41](https://github.com/GBOGEB/GEMINI/pull/41) versus [merged PR #40](https://github.com/GBOGEB/GEMINI/pull/40), without introducing a second broker or migrating historical inputs. The exact fixture bytes in `tests/fixtures/gmi_wire/` are **test-generated representations**, not recovered owner-signed historical packages. The source head SHAs are retained in `SOURCE_RECEIPT.json`.

- `historical_41.json` uses `proposal_profile: {schema,repository,base_sha,head_sha,changes}` and a `modify` action. The canonical broker rejects it via `AMBIGUOUS_LEGACY_PROFILE` *before reading an artifact*.
- `canonical_40.json` uses `profile: gmi.proposal_profile.v1` plus `proposal: {repo,base_sha,intent,changes}` with `replace` + `artifact_ref`. Production `parse_profile` accepts this fixture and opens the bounded fixture artifact.
- A mixed manifest carrying both markers must fail closed. Manifest digest identity remains stable under map-key reorder, but historical and canonical shapes have **different digests**.
- Two manifest contents that reuse one `session_id` with changed intent have different digests; this **does not** determine whether `CHANGED` replay/supersession is authorized or safe.

## Owner decisions necessary for B09/B26

1. Explicitly accept canonical #40 v1 + permanent fail-closed historical #41 input, **or** authorize an independently versioned and reviewed conversion. Never silently convert the v1 marker in place.
2. Decide whether changed digest under identical session is `CHANGED` with bounded supersession or REJECT pending a distinct session ID, including replay, stale-head and ledger-locking semantics. The tests above show identity differences, **not permission**.
3. Bind one owner-approved wire/version contract to the observed exact-source native W1 snapshot, W2 corpus, GEMINI main protection and independent review. Record the source evidence in issue #44 and the Hub B09/B26 ledger.

The fixture set is intentionally standalone and must not alter `src/proposal_broker.py`, `src/handover_batch.py`, Google Drive ACL, GitHub protection or any default branch. `formal_credit_delta=0`, `authority_transfer=false`, `hosted_IC3=false`, `merge_admission=HOLD`.

## Source-run corpus and replay results (2026-12-25)

`tests/fixtures/gmi_wire/source_run/` holds two packages written by the real historical code: #41 at `e8481490` and #40 at `d875206a`, each through its own test helper. `SOURCE_RUN_RECEIPT.json` pins the source blobs, file SHA-256 values, manifest digests and the verdict each version gave. They are real code output, not packages an owner sent.

| Case | #41 code | Current broker |
|---|---|---|
| #41 package | `CLEAN` | `REJECT` / `AMBIGUOUS_LEGACY_PROFILE` |
| #40 package | not run | parses as canonical |
| Same session, new digest | `HOLD` / `SESSION_REUSE_OR_INVALID_IDEMPOTENCY` | `PLAN` |
| Latest package resent | `NOOP_DUPLICATE` (by source reading) | `SKIP` |
| A, then B, then old A resent; B not merged | `HOLD` (by source reading) | `REJECT` / `SUPERSEDED_REPLAY` (was `PLAN`, superseding B) |
| Same, after B is merged | not run | `REJECT` / `SUPERSEDED_REPLAY` (`CONFLICT` with an older ledger) |

### Owner decisions, 2026-12-25

- **W-01:** `profile: gmi.proposal_profile.v1` plus `proposal:` is the only v1 wire. The #41 `proposal_profile:` shape stays rejected permanently, with no conversion.
- **R-01:** a package that its session has already replaced is rejected when it is sent again.

These settle items 1 and 2 of "Owner decisions necessary" above. The ledger now keeps `superseded_manifest_digests` per session, and the broker rejects any digest in it.

**Limits.** Replacements made before this change are not in older ledgers, so they cannot be recognised. Identity is the manifest digest: old content sent with an edited manifest counts as a new revision, and it still gets the base, conflict and human-review checks.
