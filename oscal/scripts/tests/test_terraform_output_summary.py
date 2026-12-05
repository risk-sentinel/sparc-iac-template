"""Tests for scripts/terraform_output_summary.py (#788).

The property that matters: no sensitive value ever reaches the rendered
summary, whatever its type. Everything else is presentation.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "scripts/terraform_output_summary.py"

SECRET = "BPr9-canary-SMTP-secret-value-0123456789"


@pytest.fixture(scope="module")
def tos():
    spec = importlib.util.spec_from_file_location("terraform_output_summary", str(SCRIPT))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _outputs():
    return {
        "ses_smtp_password": {"sensitive": True, "type": "string", "value": SECRET},
        "db_credentials": {"sensitive": True, "type": ["object", {}], "value": {"password": SECRET}},
        "tokens": {"sensitive": True, "type": ["list", "string"], "value": [SECRET]},
        "alb_dns_name": {"sensitive": False, "type": "string", "value": "example-alb.example.com"},
        "profile_scan_role_arns": {"sensitive": False, "type": ["map", "string"],
                                   "value": {"cis-aws-foundations-baseline":
                                             "arn:aws:iam::123456789012:role/example-cis-aws-foundations-baseline-scan"}},
        "enabled": {"sensitive": False, "type": "bool", "value": True},
        "unset": {"sensitive": False, "type": "string", "value": None},
    }


@pytest.mark.parametrize("redact", [False, True])
def test_no_sensitive_value_is_ever_rendered(tos, redact):
    out = tos.render(_outputs(), title="ECS Deploy", redact=redact)
    assert SECRET not in out
    for name in ("ses_smtp_password", "db_credentials", "tokens"):
        assert f"| `{name}` | {tos.WITHHELD} |" in out, "the output is still listed, by name"


def test_maps_and_lists_are_rendered_not_dropped(tos):
    out = tos.render(_outputs())
    assert "cis-aws-foundations-baseline: `arn:aws:iam::123456789012:role/" in out
    assert "| `enabled` | `true` |" in out
    assert "| `unset` | — |" in out


def test_account_ids_redacted_only_on_request(tos):
    assert "123456789012" in tos.render(_outputs())
    red = tos.render(_outputs(), redact=True)
    assert "123456789012" not in red and "[account]" in red


def test_pipes_and_newlines_cannot_break_the_table(tos):
    out = tos.render({"x": {"sensitive": False, "value": "a|b\nc"}})
    assert "| `x` | `a\\|b c` |" in out


def test_cli_end_to_end_and_fails_loud_on_bad_input(tmp_path):
    ok = subprocess.run([sys.executable, str(SCRIPT), "--title", "T"],
                        input=json.dumps(_outputs()), capture_output=True, text=True)
    assert ok.returncode == 0 and ok.stdout.startswith("## T")
    assert SECRET not in ok.stdout and SECRET not in ok.stderr
    bad = subprocess.run([sys.executable, str(SCRIPT)], input="not json", capture_output=True, text=True)
    assert bad.returncode == 1
    empty = subprocess.run([sys.executable, str(SCRIPT)], input="", capture_output=True, text=True)
    assert empty.returncode == 1


def test_no_workflow_summarises_outputs_without_the_script():
    """Regression guard: an inline `terraform output -json | jq` in a workflow is
    how #788 happened. Every summary must go through the script."""
    offenders = []
    for wf in (REPO_ROOT / ".github").rglob("*.yml"):
        for n, line in enumerate(wf.read_text().splitlines(), 1):
            if "terraform output -json" in line and "jq" in line and not line.lstrip().startswith("#"):
                offenders.append(f"{wf.relative_to(REPO_ROOT)}:{n}")
    assert not offenders, f"inline jq over terraform output -json: {offenders}"
