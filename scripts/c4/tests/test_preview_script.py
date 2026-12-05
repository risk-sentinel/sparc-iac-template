"""Tests for scripts/c4/preview.sh, the local C4 diagram preview (#800).

The script is driven as a subprocess. `terraform` and `npx` are replaced with
stubs on PATH, so the tests need neither Terraform nor Node and never touch the
network.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

_C4_DIR = Path(__file__).resolve().parent.parent
_SCRIPT = _C4_DIR / "preview.sh"
_FIXTURES = Path(__file__).resolve().parent / "fixtures"
_MINIMAL = _FIXTURES / "tfstate-ecs-minimal.json"
_EMPTY = _FIXTURES / "tfstate-empty.json"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


def _stub(bin_dir: Path, name: str, body: str) -> None:
    path = bin_dir / name
    path.write_text("#!/usr/bin/env bash\n" + body + "\n")
    path.chmod(0o755)


def _run(*args, tmp_path: Path, stubs: dict | None = None, script: Path = _SCRIPT):
    """Run preview.sh with TMPDIR inside tmp_path and optional stubbed tools."""
    env = dict(os.environ)
    scratch = tmp_path / "tmp"
    scratch.mkdir(exist_ok=True)
    env["TMPDIR"] = str(scratch)
    if stubs:
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir(exist_ok=True)
        for name, body in stubs.items():
            _stub(bin_dir, name, body)
        env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    return subprocess.run(
        ["bash", str(script), *args], capture_output=True, text=True, env=env,
    )


def _leftover_work_dirs(tmp_path: Path) -> list:
    return list((tmp_path / "tmp").glob("c4-preview-work.*"))


# ---------------------------------------------------------------------------
# Arguments
# ---------------------------------------------------------------------------


def test_help_exits_zero(tmp_path):
    proc = _run("--help", tmp_path=tmp_path)
    assert proc.returncode == 0
    assert "--state-json" in proc.stdout


@pytest.mark.parametrize("args, message", [
    ((), "give --state-json FILE or --tf-dir DIR"),
    (("--state-json", "a.json", "--tf-dir", "."), "not both"),
    (("--state-json", "a.json", "--plan-file", "tfplan"), "only applies with --tf-dir"),
    (("--state-json", "a.json", "--pattern", "gke"), "--pattern must be"),
    (("--bogus",), "unknown argument"),
    (("--state-json",), "needs a file"),
])
def test_bad_arguments_exit_one(tmp_path, args, message):
    proc = _run(*args, tmp_path=tmp_path)
    assert proc.returncode == 1
    assert message in proc.stderr


def test_missing_state_file(tmp_path):
    proc = _run("--state-json", str(tmp_path / "nope.json"), tmp_path=tmp_path)
    assert proc.returncode == 1
    assert "no such file" in proc.stderr


def test_invalid_json_is_refused(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("Warning: not json\n{")
    proc = _run("--state-json", str(bad), tmp_path=tmp_path)
    assert proc.returncode == 1
    assert "not valid JSON" in proc.stderr


# ---------------------------------------------------------------------------
# Generation and the coverage gate
# ---------------------------------------------------------------------------


def test_state_json_writes_preview_and_boundary(tmp_path):
    out = tmp_path / "out"
    proc = _run("--state-json", str(_MINIMAL), "--out", str(out), "--boundary",
                tmp_path=tmp_path)
    assert proc.returncode == 0, proc.stderr
    md = (out / "ecs-architecture.md").read_text()
    assert "```mermaid" in md
    json.loads((out / "ecs-boundary.json").read_text())


def test_default_out_is_a_new_temp_dir(tmp_path):
    proc = _run("--state-json", str(_MINIMAL), tmp_path=tmp_path)
    assert proc.returncode == 0, proc.stderr
    written = [line for line in proc.stdout.splitlines() if line.startswith("preview: wrote ")]
    assert written
    path = Path(written[0].removeprefix("preview: wrote "))
    assert path.is_file()
    assert (tmp_path / "tmp") in path.parents


def _state_with_unknown_type(tmp_path: Path) -> Path:
    state = json.loads(_MINIMAL.read_text())
    state["values"]["root_module"].setdefault("resources", []).append({
        "address": "aws_made_up_service.a", "mode": "managed",
        "type": "aws_made_up_service", "name": "a",
        "provider_name": "registry.terraform.io/hashicorp/aws", "values": {},
    })
    path = tmp_path / "gap.json"
    path.write_text(json.dumps(state))
    return path


def test_coverage_gap_fails_by_default(tmp_path):
    out = tmp_path / "out"
    proc = _run("--state-json", str(_state_with_unknown_type(tmp_path)), "--out", str(out),
                tmp_path=tmp_path)
    assert proc.returncode == 3
    assert "coverage gate failed" in proc.stderr
    assert not (out / "ecs-architecture.md").exists()


def test_no_strict_allows_a_coverage_gap(tmp_path):
    out = tmp_path / "out"
    proc = _run("--state-json", str(_state_with_unknown_type(tmp_path)), "--out", str(out),
                "--no-strict", tmp_path=tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert (out / "ecs-architecture.md").is_file()


def test_empty_state_fails_loudly(tmp_path):
    proc = _run("--state-json", str(_EMPTY), "--out", str(tmp_path / "out"),
                tmp_path=tmp_path)
    assert proc.returncode != 0
    assert "no resources" in proc.stderr


# ---------------------------------------------------------------------------
# --tf-dir: the dump is private and always removed
# ---------------------------------------------------------------------------


def test_tf_dir_dumps_privately_and_cleans_up(tmp_path):
    tf_dir = tmp_path / "tf"
    tf_dir.mkdir()
    # The stub records its arguments, then emits state.
    log = tmp_path / "terraform.args"
    body = (
        f'echo "$@" > "{log}"\n'
        f'cat "{_MINIMAL}"'
    )
    out = tmp_path / "out"
    proc = _run("--tf-dir", str(tf_dir), "--out", str(out),
                tmp_path=tmp_path, stubs={"terraform": body})
    assert proc.returncode == 0, proc.stderr
    assert (out / "ecs-architecture.md").is_file()
    args = log.read_text().split()
    assert args[:4] == [f"-chdir={tf_dir}", "show", "-json", "-no-color"]
    assert "plan" not in args and "apply" not in args
    assert _leftover_work_dirs(tmp_path) == []


def test_tf_dir_passes_the_plan_file(tmp_path):
    tf_dir = tmp_path / "tf"
    tf_dir.mkdir()
    log = tmp_path / "terraform.args"
    body = f'echo "$@" > "{log}"\ncat "{_MINIMAL}"'
    proc = _run("--tf-dir", str(tf_dir), "--plan-file", "tfplan", "--out", str(tmp_path / "o"),
                tmp_path=tmp_path, stubs={"terraform": body})
    assert proc.returncode == 0, proc.stderr
    assert log.read_text().split()[-1] == "tfplan"


def test_tf_dir_show_failure_is_reported_and_cleaned_up(tmp_path):
    tf_dir = tmp_path / "tf"
    tf_dir.mkdir()
    body = 'echo "Error: No state" >&2\nexit 1'
    proc = _run("--tf-dir", str(tf_dir), tmp_path=tmp_path, stubs={"terraform": body})
    assert proc.returncode == 1
    assert "Error: No state" in proc.stderr
    assert "terraform show failed" in proc.stderr
    assert _leftover_work_dirs(tmp_path) == []


def test_tf_dir_warnings_on_stderr_do_not_reach_the_json(tmp_path):
    tf_dir = tmp_path / "tf"
    tf_dir.mkdir()
    body = f'echo "Warning: deprecated parameter" >&2\ncat "{_MINIMAL}"'
    proc = _run("--tf-dir", str(tf_dir), "--out", str(tmp_path / "o"),
                tmp_path=tmp_path, stubs={"terraform": body})
    assert proc.returncode == 0, proc.stderr


# ---------------------------------------------------------------------------
# --diff
# ---------------------------------------------------------------------------


def _isolated_copy(tmp_path: Path) -> Path:
    """A minimal repo layout, so --diff compares against a committed file we control."""
    root = tmp_path / "repo"
    (root / "scripts" / "c4").mkdir(parents=True)
    (root / "docs" / "c4").mkdir(parents=True)
    for name in ("preview.sh", "generate_diagrams.py"):
        shutil.copy2(_C4_DIR / name, root / "scripts" / "c4" / name)
    return root / "scripts" / "c4" / "preview.sh"


def test_diff_ignores_the_generated_timestamp(tmp_path):
    script = _isolated_copy(tmp_path)
    first = tmp_path / "first"
    proc = _run("--state-json", str(_MINIMAL), "--out", str(first),
                tmp_path=tmp_path, script=script)
    assert proc.returncode == 0, proc.stderr
    committed = script.parents[2] / "docs" / "c4" / "ecs-architecture.md"
    text = (first / "ecs-architecture.md").read_text()
    stamp = "Auto-generated from Terraform state on "
    assert stamp in text
    start = text.index(stamp) + len(stamp)
    committed.write_text(text[:start] + "2000-01-01T00:00:00Z" + text[start + 20:])

    proc = _run("--state-json", str(_MINIMAL), "--out", str(tmp_path / "second"), "--diff",
                tmp_path=tmp_path, script=script)
    assert proc.returncode == 0, proc.stderr
    assert "identical to the committed diagram" in proc.stdout


def test_diff_shows_a_real_change_without_failing(tmp_path):
    script = _isolated_copy(tmp_path)
    committed = script.parents[2] / "docs" / "c4" / "ecs-architecture.md"
    committed.write_text("# an older diagram\n")
    proc = _run("--state-json", str(_MINIMAL), "--out", str(tmp_path / "o"), "--diff",
                tmp_path=tmp_path, script=script)
    assert proc.returncode == 0, proc.stderr
    assert "-# an older diagram" in proc.stdout


# ---------------------------------------------------------------------------
# --render (npx stubbed: no Node, no network)
# ---------------------------------------------------------------------------


def test_render_passes_the_pinned_cli_and_succeeds(tmp_path):
    log = tmp_path / "npx.args"
    proc = _run("--state-json", str(_MINIMAL), "--out", str(tmp_path / "o"), "--render",
                tmp_path=tmp_path, stubs={"npx": f'echo "$@" > "{log}"'})
    assert proc.returncode == 0, proc.stderr
    assert "@mermaid-js/mermaid-cli@" in log.read_text()


def test_render_failure_exits_four(tmp_path):
    proc = _run("--state-json", str(_MINIMAL), "--out", str(tmp_path / "o"), "--render",
                tmp_path=tmp_path, stubs={"npx": 'echo "Parse error on line 3" >&2\nexit 1'})
    assert proc.returncode == 4
    assert "render failed" in proc.stderr
