# Main_Protect: ready-to-apply rulesets for issue #50

**Status:** proposal. Nothing here has been applied. Live ruleset `26381197`, read on 2026-12-25, still contains only `deletion` and `non_fast_forward`.

## Why two stages

| Stage | File | What it adds | Can the owner still merge alone? |
|---|---|---|---|
| A | [`main_protect.stage_a_ci.json`](../../../config/federation/rulesets/main_protect.stage_a_ci.json) | PR required, three required checks, branch up to date, review threads resolved | Yes |
| B | [`main_protect.stage_b_review.json`](../../../config/federation/rulesets/main_protect.stage_b_review.json) | Stage A plus one approval, fresh after the last push | **No** |

GitHub does not let authors approve their own PRs, and this ruleset has no bypass. Across the 14 PRs sampled below, the only reviewer was the Codex connector bot, and it only commented. Applying Stage B before a second eligible reviewer exists would block every PR the owner opens. Stage A closes the CI gap now; it does **not** complete #50.

## Evidence for the three checks

- PRs #45–#47, #49, #51–#55 and #57–#61: all three check names were produced on all 14 final heads. They were green on 13.
- PR [#51](https://github.com/GBOGEB/GEMINI/pull/51) is the exception, and it shows the gap. It merged at 16:48:53Z on 2026-11-10. `JADE CI … / Tests` failed at 16:49:49Z and `Run (ubuntu-latest - Py 3.9)` failed at 16:49:58Z. No rule made the merge wait for them. PR #52 then repaired `main`.
- The third check is skipped when `JADE CI … / Tests` fails. GitHub can count a skipped required job as passing, so keep the `Tests` check in the set and never require the build check alone.

## Apply (owner, needs admin)

```bash
# Keep the current ruleset as the rollback file.
gh api repos/GBOGEB/GEMINI/rulesets/26381197 \
  --jq '{name,target,enforcement,bypass_actors,conditions,rules}' > main_protect.rollback.json

# Stage A
gh api -X PUT repos/GBOGEB/GEMINI/rulesets/26381197 \
  --input config/federation/rulesets/main_protect.stage_a_ci.json

# Read back what is effective on main
gh api repos/GBOGEB/GEMINI/rules/branches/main --jq '.[].type'

# Roll back
gh api -X PUT repos/GBOGEB/GEMINI/rulesets/26381197 --input main_protect.rollback.json
```

## Prove it before closing #50

| Canary | Stage | Expected |
|---|---|---|
| Draft PR with a deliberately failing test | A | Merge blocked |
| PR with an unresolved review thread | A | Merge blocked |
| PR approved, then pushed again | B | Merge blocked until re-approved |
| Clean PR, green checks, approval from someone other than the author | B | Merge allowed |

Record the PR number, head SHA and check IDs for each in #50.
