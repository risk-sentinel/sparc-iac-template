# ADR-0002: Tool versions come from the signed images, not from hand-pinned strings

**Date:** 2026-12-03
**Status:** proposed
**Deciders:** sparc-iac owner

## Context

The pipeline's scanners and evidence tools (hdf, saf, cinc-auditor, TruffleHog, Trivy, Grype)
reach sparc-iac's CI by two routes:

1. **Inside a signed CBS image pinned by digest** (`sparc-ci-runner`, 16 pins). A new release
   arrives as a pin-bump issue (#876, #878), and moving the digest moves every tool at once,
   with release notes, signature, SBOM and CVE review attached.
2. **As plain version strings that a script downloads at run time.** Dependabot can't see
   these; it tracks `uses:` refs, image references and package manifests, not `env:` values.

Route 2 today (2026-12-03):

| Where | Pins |
|---|---|
| dev-sec-ops-baseline `secret-scan-hdf.yml` | `TRUFFLEHOG_VERSION: '3.96.0'`; `sparc-auditor:v1.8.0` by **tag** |
| container-build-sign `sca-scan.yml` | `TRIVY_VERSION`, `GRYPE_VERSION`, `HDF_CLI_VERSION` |
| sparc-iac golden AMI | hdf / saf / cinc, the same values in 3 files (`golden-ami.pkr.hcl`, `toolchain.sh`, `cis-rhel9-golden-ami.yml` inputs) |
| sparc-iac DB-scanner runner | `cinc_auditor_version` |
| sparc-iac public-template `sonarqube-hdf.yml` | `HDF_CLI_VERSION`, `SAF_VERSION` |

hdf 3.8.0 alone is written down in about 8 places across 3 repositories. The cost of route 2
became visible on 2026-12-03. The secret scan's TruffleHog sat at 3.96.0 (July) while the
runner image carried 3.100.1. Nothing bumps an `env:` string, and the stale detector reported
12 "verified" Lob findings that were Python test function names
(dev-sec-ops-baseline#100, #884). Earlier, the v0.10.1 secret scan had checked out tools from
a branch rather than a pin, and failed every run (#879).

## Decision

**Every tool a CI lane runs comes from a signed CBS image pinned by digest, and the
calling repository owns that digest.**

1. **Container lanes run inside the image.** A reusable workflow does not download a scanner
   at run time; it runs the tool from the image.
2. **Reusable workflows take the image as an input.** For example, `secret-scan-hdf.yml` and
   `sca-scan.yml` accept `runner_image` (a digest reference). sparc-iac passes the same runner
   digest it pins everywhere else, so one bump moves every lane. A reusable keeps a default for
   other callers, pinned **by digest**, never by tag.
3. **EC2 hosts read their versions from the image.** CBS stamps each bundled tool's version
   into the image's OCI labels (`org.risk-sentinel.tool.hdf=3.8.0`, …). The golden AMI build and
   the DB-scanner runner read them from the pinned digest (`crane config` / `skopeo inspect`)
   instead of carrying their own defaults. The three golden-AMI copies collapse to one source.
4. **Exception: the public template.** Its copies are self-contained for adopters (#741, #745)
   and keep explicit versions. A pin-freshness check (Phase 4) compares them with the private
   runner's labels.

## Alternatives Considered

### Alternative A: Keep the strings, automate the bumps (Renovate regex managers)
- **Pros:** small change; Renovate's `customManagers` can track `env:` versions.
- **Cons:** adds a second dependency bot alongside Dependabot. Every pin still exists
  separately, so lanes can still disagree on a version, and each bump is reviewed N times.
  Tools fetched at run time are not covered by the image's signature, SBOM or CVE review.
- **Why rejected as the end state:** it automates the duplication instead of removing it.
  Acceptable as a stopgap for the template (Phase 4).

### Alternative B: One shared versions manifest (for example `tools.lock.json` in CBS)
- **Pros:** one file to edit.
- **Cons:** every consumer reads it at run time, by branch or by pin, which recreates the #879
  failure (tools from `main`). It also isn't signed or scanned like an image.
- **Why rejected:** the image already is a signed, scanned, immutable manifest of its tools.

### Alternative C: Do nothing
- **Cons:** versions keep drifting in places nobody watches, as TruffleHog did for 4 months, and
  the evidence those lanes produce is made by tools outside the reviewed toolchain.
- **Why rejected:** the drift has already produced false findings in the evidence stream.

## Consequences

**What becomes easier:**
- One bump (the runner digest) moves every lane's tools. Each tool version is reviewable in
  one CBS release note.
- Every tool that produces evidence is covered by the image's cosign signature, SBOM and
  baseline review.
- The golden AMI stops carrying three copies of the same versions.

**What becomes harder:**
- A tool fix needs a CBS image release before any lane gets it. That's slower for an urgent
  scanner fix, by design.
- dev-sec-ops-baseline and container-build-sign change their reusable interfaces (a new input),
  and other callers must keep working through the default.

**Risks:**
- *A lane depends on the runner for a tool it does not ship.* Mitigation: CBS smoke tests
  assert every labelled tool runs; a reusable fails fast if a tool is missing from the image.
- *Image size grows as lanes move in.* Mitigation: CBS's existing per-image size and CVE
  review; split images by role (runner vs auditor) as today.

## Implementation Plan

### Scope

**IN scope:**
- CBS: tool-version OCI labels on `sparc-ci-runner` and `sparc-auditor`.
- dev-sec-ops-baseline `secret-scan-hdf.yml`: `runner_image` input; TruffleHog from the image;
  `sparc-auditor` default by digest.
- CBS `sca-scan.yml`: `runner_image` input; Trivy, Grype and hdf from the image.
- sparc-iac: pass the runner digest to both reusables; the golden AMI and DB-scanner runner
  read versions from labels; a pin-freshness check for the public template.

**OUT of scope:**
- The registry the image comes from (ADR-0001, rejected: it stays on Docker Hub).
- Tools used only by the application images (sparc, nginx, heimdall).

### Phases

#### Phase 1: Tool-version labels (container-build-sign; unblocked)
**Acceptance criteria:**
- [ ] `sparc-ci-runner` and `sparc-auditor` carry `org.risk-sentinel.tool.<name>=<version>` for
      every bundled scanner and evidence tool.
- [ ] CBS smoke tests fail if a label disagrees with `<tool> --version` in the image.

#### Phase 2: Reusables take the image (dev-sec-ops-baseline, container-build-sign; blocked by Phase 1)
**Acceptance criteria:**
- [ ] `secret-scan-hdf.yml` and `sca-scan.yml` accept `runner_image`. With it set, every tool runs
      from that image; with it unset, from a digest-pinned default.
- [ ] No `*_VERSION` download remains in either reusable.
- [ ] Existing callers that pass nothing still pass.

#### Phase 3: sparc-iac consumes it (sparc-iac; blocked by Phase 2)
**Files:** `.github/workflows/secret-scan-hdf-emit.yml`, `.github/workflows/sbom-and-sca.yml`
(pass `runner_image`); `AWS/ECS/modules/cis_rhel9_runner/packer/{golden-ami.pkr.hcl,scripts/toolchain.sh}`,
`.github/workflows/cis-rhel9-golden-ami.yml`, `AWS/ECS/modules/db_scanner_runner/variables.tf`
(read versions from the pinned image's labels).

**Acceptance criteria:**
- [ ] Both lanes' logs show the tool versions from the runner digest sparc-iac pins.
- [ ] The golden AMI build resolves hdf / saf / cinc from labels; no literal version remains in
      the three files.
- [ ] `hdf validate --type results` passes on both lanes' evidence.

#### Phase 4: Template pin-freshness check (sparc-iac; blocked by Phase 1)
**Files:** a scheduled workflow comparing the public-template copies' explicit versions with the
runner image's labels, opening an issue on drift.

**Acceptance criteria:**
- [ ] A template version older than the runner's label opens one issue, deduplicated.

### Verification Strategy
- After Phase 3, `grep -rnE "_VERSION:\s*'?v?[0-9]"` over sparc-iac's private workflows and the
  two reusables returns nothing.
- A runner bump PR shows every lane picking up the new tool versions with no other edit.
