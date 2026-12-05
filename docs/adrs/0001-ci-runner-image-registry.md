# ADR-0001: Pull the CI runner image from GHCR, not Docker Hub

**Date:** 2026-12-03
**Status:** rejected (2026-12-04)
**Deciders:** sparc-iac owner

## Resolution

Rejected on 2026-12-04. The organization upgraded its Docker Hub plan the same day, and
that removes the failure this ADR set out to fix: the shared pull-rate limit that blocked
every Plan job on #884. Since the upgrade, container pulls have succeeded, including the
FedRAMP Compliance reruns that had failed on the limit. The runner image stays on Docker Hub,
pinned by digest. Nothing in this ADR was implemented, so nothing needs to be undone.

The rest of this record is kept as written, for the analysis of the alternatives.

## Context

Every private sparc-iac CI job that runs in `sparc-ci-runner` pulls the image from Docker Hub
(`risksentinel/sparc-ci-runner@sha256:…`, 16 pins in 10 workflows), authenticated with the
org's `DOCKERHUB_USERNAME` / `DOCKERHUB_TOKEN`. GitHub-hosted runners don't cache images, so
every container job is a full pull of a ~1 GB image. Over the 7 days to 2026-12-03 that was
**320 pulls** across 172 workflow runs (about 46 a day). A Compliance run alone starts 7
containers (#863).

On 2026-12-03, after a day of four merges and their PR runs, every Plan job on #884 failed
before running anything: `You have reached your pull rate limit for Docker Personal`. The
pipeline is the change-control gate for the boundary, so an exhausted third-party quota
blocks merges and deploys.

container-build-sign (CBS) already publishes the same signed digest to two registries:
Docker Hub (public) and this account's private ECR `sparc-ci-runner`. Forces:

- **Cost.** GitHub-hosted runners run in Azure. A pull from ECR is AWS data transfer out to
  the internet, about $0.09/GB beyond the first 100 GB a month. At today's volume that is
  roughly 1.3 TB/month, **about $110–120/month**, against $0 for Docker Hub.
- **Authentication timing.** A job's `container:` image is pulled before any step runs, so
  the job cannot assume an AWS role first. ECR needs a token minted earlier and passed in
  through `container.credentials`.
- **Retention.** ECR `sparc-ci-runner` keeps only the 3 newest `v*` versions (lifecycle
  rule 3). The image pin guard (#834) protects only images ECS services run, not digests
  pinned in workflows. Docker Hub never expires an image.
- **Public template.** `sparc-iac-template` adopters cannot reach private registries, and the
  export audit refuses internal images (#745).

## Decision

Publish the runner image to the **GitHub Container Registry**
(`ghcr.io/risk-sentinel/sparc-ci-runner`, same digest, same cosign signature and attestations),
and point every private sparc-iac workflow's `container:` at it, authenticated with the job's
own token:

```yaml
container:
  image: ghcr.io/risk-sentinel/sparc-ci-runner@sha256:<digest>
  credentials:
    username: ${{ github.actor }}
    password: ${{ secrets.GITHUB_TOKEN }}
```

GHCR storage and bandwidth are currently free, and pulls from Actions with `GITHUB_TOKEN` are
not counted against any quota. The token is minted per job, scoped to the repository, expires
with the job and is masked, so no long-lived or unmasked credential is involved. The package
grants read access to the consuming repositories (sparc-iac first).

The digest stays the pin; only the registry host changes. Docker Hub remains a publish target
for the public template and outside adopters. ECR remains the registry for what runs **inside**
AWS (ECS services, the EC2 runners), where pulls are in-region.

## Alternatives Considered

### Alternative A: Pull from the private ECR (the original proposal)
A login job assumes a pull-only OIDC role, mints an ECR token with `amazon-ecr-login`
(`mask-password: false`) and hands it to the other jobs as an output for `container.credentials`.
- **Pros:** the image comes from our own AWS account; the publish already exists.
- **Cons:** about $110–120/month of data transfer at today's volume, growing with every
  added job. A 12-hour ECR token sits **unmasked** in job outputs, readable by anyone with
  repository read access. Every workflow gains a login job and a `needs:` edge. Workflow-pinned
  digests need new expiry protection.
- **Why rejected:** it costs money and adds an exposed credential to solve a problem GHCR
  solves at no cost and with no exposed credential.

### Alternative B: Self-hosted runners in AWS pulling from ECR
Run CI on EC2 (or CodeBuild-hosted runners) in the boundary's region, using the instance role and an
ECR VPC endpoint.
- **Pros:** in-region pulls with no egress cost; images can be cached between jobs; no token
  handling.
- **Cons:** we operate, patch and scan the runner fleet, and it becomes part of the boundary.
  EC2 cost replaces the egress cost. It's a larger change than this problem needs.
- **Why rejected:** disproportionate for the problem. Worth revisiting if CI moves into
  the boundary for other reasons.

### Alternative C: A paid Docker Hub plan
- **Pros:** no workflow change.
- **Cons:** a recurring per-seat cost, and the pipeline still depends on a third-party quota.
- **Why rejected:** GHCR is free, sits in the same platform as the pipeline, and removes the
  quota dependency.

### Alternative D: Do nothing, and reduce pulls (#863)
- **Pros:** no new registry. #863 is worth doing anyway: it saves minutes and pulls.
- **Cons:** it cuts pulls by a fraction, not to zero. A busy day still hits the limit.
- **Why rejected as the whole answer:** it lowers the odds without removing the failure mode.
  It remains in scope separately.

## Consequences

**What becomes easier:**
- No Docker Hub rate-limit failures on the private pipeline.
- No `DOCKERHUB_*` secrets needed by private `container:` jobs (they remain for the template).
- Pulls run between GitHub's own services, so they're likely faster.

**What becomes harder:**
- CBS publishes to a third registry, and its release must sign and attest there too.
- The public template's workflows and the private ones differ in their image host. The export
  rewrites it (scrub-map), and the export audit must check it.

**Risks:**
- *GHCR pricing changes.* GitHub commits to at least a month's notice. Mitigation: the
  digest is registry-independent, so falling back to Docker Hub is a host rewrite.
- *Package visibility or access misconfigured.* Jobs fail to pull, which is loud, not silent.
  Mitigation: a pilot workflow first (Phase 2).
- *A GHCR digest that never got published.* Mitigation: CBS's pin-bump issue names all
  three registries, and `cosign verify` runs against the GHCR reference before a pin
  moves.

## Implementation Plan

### Scope

**IN scope:**
- CBS publishes, signs and attests `sparc-ci-runner` to GHCR (container-build-sign change).
- sparc-iac's 10 private workflows (16 pins) pull from GHCR with `GITHUB_TOKEN`.
- The export keeps the public template on Docker Hub, and the export audit enforces it.
- `docs/dev/ci_runner_pinning.md` updated: host, auth, bump procedure.

**OUT of scope:**
- Moving ECS or EC2 runner images off ECR (they pull in-region).
- #863's job consolidation (separate, complementary).
- Self-hosted runners (Alternative B).
- Tool-version decoupling (ADR-0002).

### Phases

#### Phase 1: Publish to GHCR (container-build-sign; unblocked)
**Files:** container-build-sign's runner publish workflow and release checklist (CBS repo).

**Acceptance criteria:**
- [ ] `ghcr.io/risk-sentinel/sparc-ci-runner@<digest>` exists for the current release with
      the same digest as Docker Hub and ECR.
- [ ] `cosign verify` and `cosign verify-attestation --type cyclonedx` pass against the GHCR
      reference with the CBS identity.
- [ ] The package grants read access to `risk-sentinel/sparc-iac`.
- [ ] The pin-bump issue CBS files lists the GHCR reference.

**Verification:** `cosign verify --certificate-identity-regexp=… ghcr.io/risk-sentinel/sparc-ci-runner@sha256:<digest>`

#### Phase 2: Pilot one workflow (sparc-iac; blocked by Phase 1)
**Files:** Modify `.github/workflows/validate.yml` (`container.image`, `container.credentials`, `permissions: packages: read`).

**Acceptance criteria:**
- [ ] The Validate job pulls from `ghcr.io` with `GITHUB_TOKEN` on a PR and on `main`.
- [ ] The `Validate` required check name is unchanged.
- [ ] The job log shows the GHCR digest and no Docker Hub pull.

**Verification:** the PR's Validate run log, "Initialize containers" step.

#### Phase 3: Roll out to every private workflow (sparc-iac; blocked by Phase 2)
**Files:** Modify the other 9 workflows with `container:` jobs; `scripts/public_export/scrub-map.yml`
(rewrite `ghcr.io/risk-sentinel/sparc-ci-runner` → `risksentinel/sparc-ci-runner` and the
credentials back to `DOCKERHUB_*` for the template); `docs/dev/ci_runner_pinning.md`;
`docs/dev/secrets_variables.md` (DOCKERHUB_* now template-only).

**Acceptance criteria:**
- [ ] `grep -rn "risksentinel/sparc-ci-runner" .github/workflows` returns nothing.
- [ ] Every container job has `packages: read` in its effective permissions.
- [ ] The export plus `audit_export.py` locally: CLEAN, with Docker Hub references in the template.
- [ ] A full main pipeline (Compliance, Deploy on Merge, drift checks) runs green on GHCR.
- [ ] Required check names unchanged (ruleset 14527069).

**Verification:** `scripts/public_export/export.sh` + `audit_export.py`, and the main pipeline runs.

### Verification Strategy
- Before and after: count Docker Hub pulls per week (target 0 from private workflows).
- A deliberately unreachable package (a fork, or revoked access) fails loudly at
  "Initialize containers".
- The digest is unchanged across the move, so the toolchain is byte-for-byte the same.
