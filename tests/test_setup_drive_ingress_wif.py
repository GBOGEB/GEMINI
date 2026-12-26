"""Plan-mode contract of the owner-run WIF setup script (issue #12). No Google or GitHub access."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "setup_drive_ingress_wif.sh"
WORKFLOW = (ROOT / ".github" / "workflows" / "drive_ingress.yml").read_text(encoding="utf-8")

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="bash script")


def _run(*args: str) -> subprocess.CompletedProcess:
    # An empty PATH apart from the shell tools proves that plan mode needs neither gcloud nor gh.
    return subprocess.run(
        ["/bin/bash", str(SCRIPT), *args], capture_output=True, text=True, check=False,
        env={"PATH": "/usr/bin:/bin"},
    )


def test_plan_mode_is_the_default_and_only_prints() -> None:
    result = _run("demo-project-1")
    assert result.returncode == 0, result.stderr
    assert "MODE=plan-only" in result.stdout
    commands = [line for line in result.stdout.splitlines() if line.startswith("PLAN:")]
    assert len(commands) == 7
    assert all(line.startswith(("PLAN: gcloud ", "PLAN: gh variable set ")) for line in commands)


def test_trust_is_limited_to_one_repository_and_one_workflow_on_main() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    condition = re.search(r'^CONDITION="(.+)"$', source, re.MULTILINE)
    assert condition is not None
    for claim in ("assertion.repository_id ==", "assertion.repository_owner_id ==", "assertion.workflow_ref =="):
        assert claim in condition.group(1)
    assert "||" not in condition.group(1)
    assert "drive_ingress.yml@refs/heads/main" in source
    assert "attribute.repository_id/1255477343" in _run("demo-project-1").stdout


def test_script_matches_the_workflow_and_never_makes_a_key() -> None:
    output = _run("demo-project-1").stdout
    folder = re.search(r"GDRIVE_FOLDER_ID: (\S+)", WORKFLOW)
    assert folder is not None and folder.group(1) in output
    for variable in ("GCP_WORKLOAD_IDENTITY_PROVIDER", "GCP_DRIVE_SERVICE_ACCOUNT"):
        assert "vars." + variable in WORKFLOW and variable in output
    assert "keys create" not in SCRIPT.read_text(encoding="utf-8")


def _apply_with_fake_gcloud(tmp_path: Path, providers: str) -> tuple[subprocess.CompletedProcess, str]:
    """Run --apply against stub gcloud and gh commands that only log what they were asked to do."""
    log = tmp_path / "calls.log"
    (tmp_path / "gcloud").write_text(
        "#!/bin/bash\n"
        f'echo "gcloud $*" >> "{log}"\n'
        'case "$*" in\n'
        '  "projects describe"*) echo 123456789 ;;\n'
        f'  *"providers list"*) printf "{providers}" ;;\n'
        "esac\n", encoding="utf-8")
    (tmp_path / "gh").write_text(f'#!/bin/bash\necho "gh $*" >> "{log}"\n', encoding="utf-8")
    for name in ("gcloud", "gh"):
        (tmp_path / name).chmod(0o755)
    result = subprocess.run(
        ["/bin/bash", str(SCRIPT), "demo-project-1", "--apply"], capture_output=True, text=True, check=False,
        env={"PATH": f"{tmp_path}:/usr/bin:/bin"},
    )
    return result, log.read_text(encoding="utf-8")


def test_apply_uses_a_dedicated_pool(tmp_path: Path) -> None:
    result, calls = _apply_with_fake_gcloud(tmp_path, "gemini-drive-ingress\\n")
    assert result.returncode == 0, result.stderr
    assert "workloadIdentityPools/gemini-drive-ingress/attribute.repository_id/1255477343" in calls
    assert "workloadIdentityPools/github/" not in calls


def test_apply_stops_before_the_binding_if_the_pool_is_shared(tmp_path: Path) -> None:
    result, calls = _apply_with_fake_gcloud(tmp_path, "gemini-drive-ingress\\nother-github\\n")
    assert result.returncode == 2 and "other-github" in result.stderr
    assert "add-iam-policy-binding" not in calls and "variable set" not in calls


@pytest.mark.parametrize("args", [(), ("Bad Project",), ("demo-project-1", "--aply")])
def test_bad_arguments_stop_before_any_step(args: tuple) -> None:
    result = _run(*args)
    assert result.returncode == 2 and "PLAN:" not in result.stdout
