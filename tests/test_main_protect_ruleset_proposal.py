"""The proposed Main_Protect rulesets (issue #50) must stay safe to apply. Nothing here applies them."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

import yaml

from src.federation_admission_probe import audit
from tests.test_federation_admission_probe import S, complete_example

ROOT = Path(__file__).resolve().parents[1]
RULESETS = ROOT / "config" / "federation" / "rulesets"
WORKFLOW = ROOT / ".github" / "workflows" / "generate_blsn_reports.yml"
STAGE_A = "main_protect.stage_a_ci.json"
STAGE_B = "main_protect.stage_b_review.json"


def _load(name):
    return json.loads((RULESETS / name).read_text(encoding="utf-8"))


def _rule(ruleset, kind):
    return next(rule for rule in ruleset["rules"] if rule["type"] == kind)


def _audit(name):
    ruleset = _load(name)
    snapshot = complete_example()
    snapshot["ruleset"] = ruleset
    snapshot["observed"]["check_runs"] = [
        {"name": c["context"], "head_sha": S, "status": "completed", "conclusion": "success",
         "steps_count": 1, "integration_id": c["integration_id"]}
        for c in _rule(ruleset, "required_status_checks")["parameters"]["required_status_checks"]
    ]
    return audit(snapshot)


class MainProtectProposalTests(unittest.TestCase):
    def test_current_protection_is_kept_and_nobody_can_bypass(self):
        for name in (STAGE_A, STAGE_B):
            ruleset = _load(name)
            kinds = [rule["type"] for rule in ruleset["rules"]]
            self.assertEqual(kinds, ["deletion", "non_fast_forward", "pull_request", "required_status_checks"])
            self.assertEqual(ruleset["bypass_actors"], [])
            self.assertEqual(ruleset["conditions"]["ref_name"], {"include": ["~DEFAULT_BRANCH"], "exclude": []})

    def test_required_checks_come_from_a_workflow_that_runs_on_every_pr(self):
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        trigger = workflow[True]["pull_request"]  # YAML 1.1 reads the key `on` as True
        self.assertEqual(trigger, {"branches": ["main"]})
        jobs = workflow["jobs"]
        matrix = jobs["full-matrix-validation"]
        self.assertEqual(matrix["name"], "Run (${{ matrix.os }} - Py ${{ matrix.python-version }})")
        self.assertIn("ubuntu-latest", matrix["strategy"]["matrix"]["os"])
        self.assertIn("3.9", matrix["strategy"]["matrix"]["python-version"])
        self.assertNotIn("if", matrix)
        self.assertNotIn("if", jobs["ci"])
        expected = {
            "Run (ubuntu-latest - Py 3.9)",
            jobs["ci"]["name"] + " / Tests (zero-test guard + coverage floor)",
            jobs["ci"]["name"] + " / Build once and hash the artefact",
        }
        for name in (STAGE_A, STAGE_B):
            checks = _rule(_load(name), "required_status_checks")["parameters"]["required_status_checks"]
            self.assertEqual({check["context"] for check in checks}, expected)
            self.assertEqual({check["integration_id"] for check in checks}, {15368})

    def test_stage_a_does_not_claim_to_finish_issue_50(self):
        result = _audit(STAGE_A)
        self.assertEqual(result["verdict"], "HOLD")
        self.assertIn("INDEPENDENT_REVIEW_NOT_REQUIRED", result["reason_codes"])
        self.assertIn("REVIEW_FRESHNESS_POLICY_WEAK", result["reason_codes"])

    def test_stage_b_satisfies_the_probe_but_still_authorizes_nothing(self):
        result = _audit(STAGE_B)
        self.assertEqual(result["verdict"], "STRUCTURAL_EVIDENCE_COMPLETE_UNATTESTED")
        self.assertFalse(result["merge_authorized"])


if __name__ == "__main__":
    unittest.main()
