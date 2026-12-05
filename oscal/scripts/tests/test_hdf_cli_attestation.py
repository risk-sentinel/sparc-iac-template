"""#225, #835: an attestation applied with the hdf CLI reaches the OSCAL SAR.

Every HDF file here is made by the `hdf` CLI, the documented way (hdf-libs
site/docs/guides/amendments-workflow.md). Only tool inputs are committed:

- fixtures/attestation/aws-config-access-keys-rotated.json: AWS Config output,
  hdf-libs' aws-config-to-hdf `minimal.json` fixture with the rule's
  evaluations set to INSUFFICIENT_DATA, so the requirement needs a manual review;
- fixtures/attestation/attestation-spec.json: the reviewer's attestation, in the
  `hdf amend create --from` spec format.

The chain:

  hdf convert --from aws-config        -> results.json           (notReviewed)
  hdf amend create --from <spec>       -> attestation.amendments.json
  hdf amend verify
  hdf amend apply                      -> results-attested.json  (passed)
  hdf convert --to oscal-sar           -> attestation.sar.json

and `hdf validate --type <type>` runs on every HDF file it writes.

Since hdf 3.7.1 (ADR-0014, hdf-libs #402) an override's reason, reviewer and
expiry are carried in the SAR finding's `target.status.remarks`; that is what
these tests check.

Set HDF_TEST_ARTIFACT_DIR to keep the generated files (CI writes them to
scan-results/attestation/, which the compliance artifact uploads). Skips where
the CLI is absent (it is baked into the sparc-ci-runner image).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

HDF = shutil.which("hdf")
pytestmark = pytest.mark.skipif(HDF is None, reason="hdf CLI not on PATH (runner-only)")

REQUIREMENT_ID = "config-rule-EXAMPLE0001"


def _hdf(*args: str) -> str:
    proc = subprocess.run([HDF, *args], capture_output=True, text=True)
    assert proc.returncode == 0, f"hdf {' '.join(args)} failed:\n{proc.stdout}\n{proc.stderr}"
    return proc.stdout


def _validate(path: Path, doc_type: str) -> None:
    _hdf("validate", str(path), "--type", doc_type)


def _requirement(results: dict) -> dict:
    reqs = [r for b in results["baselines"] for r in b["requirements"] if r["id"] == REQUIREMENT_ID]
    assert len(reqs) == 1
    return reqs[0]


@pytest.fixture(scope="module")
def outdir(tmp_path_factory) -> Path:
    keep = os.environ.get("HDF_TEST_ARTIFACT_DIR")
    if keep:
        path = Path(keep)
        path.mkdir(parents=True, exist_ok=True)
        return path
    return tmp_path_factory.mktemp("attestation")


@pytest.fixture(scope="module")
def chain(outdir, fixtures_dir) -> dict:
    src = fixtures_dir / "attestation"
    results = outdir / "results.json"
    amendments = outdir / "attestation.amendments.json"
    attested = outdir / "results-attested.json"
    sar = outdir / "attestation.sar.json"

    _hdf("convert", "--from", "aws-config", str(src / "aws-config-access-keys-rotated.json"),
         "--nist-rev", "5", "-o", str(results))
    _validate(results, "results")

    _hdf("amend", "create", "--from", str(src / "attestation-spec.json"), "-o", str(amendments))
    _validate(amendments, "amendments")
    _hdf("amend", "verify", str(amendments), str(results))

    _hdf("amend", "apply", "--results", str(results), "--amendments", str(amendments), "-o", str(attested))
    _validate(attested, "results")

    _hdf("convert", str(attested), "--to", "oscal-sar", "--nist-rev", "5", "-o", str(sar))

    return {
        "results_counts": json.loads(_hdf("list", str(results), "--json")),
        "attested_counts": json.loads(_hdf("list", str(attested), "--json")),
        "results": json.loads(results.read_text()),
        "attested": json.loads(attested.read_text()),
        "sar": json.loads(sar.read_text()),
    }


def _finding(sar: dict) -> dict:
    findings = [f for r in sar["assessment-results"]["results"] for f in r["findings"]]
    assert len(findings) == 1
    return findings[0]


# Status comes from hdf itself (`hdf list --json`), not recomputed here.
def test_scan_needs_review_before_attestation(chain):
    counts = chain["results_counts"]
    assert (counts["requirements"], counts["not_reviewed"], counts["passed"]) == (1, 1, 0)


def test_attestation_passes_the_requirement(chain):
    counts = chain["attested_counts"]
    assert (counts["requirements"], counts["not_reviewed"], counts["passed"]) == (1, 0, 1)
    req = _requirement(chain["attested"])
    assert [o["type"] for o in req["statusOverrides"]] == ["attestation"]


def test_sar_is_assessment_results(chain):
    assert "assessment-results" in chain["sar"]


def test_attestation_reaches_sar_finding(chain):
    status = _finding(chain["sar"])["target"]["status"]
    assert status["state"] == "satisfied"
    remarks = status["remarks"]
    assert "Override: attestation" in remarks
    assert "Verified via IAM console" in remarks   # reason
    assert "annually" in remarks                   # review frequency
    assert "Applied by: reviewer (ISSO)" in remarks
    assert "Expires at: " in remarks               # expiry from the spec's 1y


def test_nist_tag_carried_to_sar(chain):
    # Whatever 800-53 tag hdf's own AWS Config mapping assigned must reach the SAR.
    tags = _requirement(chain["results"])["tags"]["nist"]
    assert tags
    blob = json.dumps(chain["sar"])
    assert all(tag in blob for tag in tags)


def test_control_identity_preserved(chain):
    assert "access-keys-rotated" in json.dumps(chain["sar"])
