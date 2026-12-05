# C4 diagrams: maintainer runbook

How the C4 architecture diagrams are built from Terraform, how to wire them into a
pipeline, and how to keep them accurate, readable and correct by C4 level as the
deployment changes. Written for the maintainers of this repository and for teams running
a similar deployment who want the same diagrams.

To read the diagrams rather than maintain them, start with
[reading-the-diagrams.md](reading-the-diagrams.md).

| Path | What it is |
| --- | --- |
| `scripts/c4/generate_diagrams.py` | The generator: `terraform show -json` in, Markdown + boundary JSON out |
| `scripts/c4/preview.sh` | Local preview: the generator run as CI runs it, written to a scratch directory |
| `scripts/c4/tests/` | Tests for both, with the state fixtures they use |
| `docs/c4/<pattern>-architecture.md` | The generated diagrams. Never edited by hand |
| `docs/c4/components/*.yml` | Level 3 descriptors for containers whose source is not in the repository |
| `oscal/boundary/<pattern>-boundary.json` | The same boundary data, machine-readable, for the OSCAL SSP |

---

## 1. What you get

One Markdown file per deployment pattern, with the C4 levels as native Mermaid C4
diagrams (`C4Context`, `C4Container`, `C4Component`, `C4Deployment`):

| View | C4 level | Derived from |
| --- | --- | --- |
| System Landscape | Landscape | IAM roles: their `Repository` tag or OIDC trust `sub` |
| System Context | 1 | Load balancer (users), OIDC trust (operators, CI), SES, evidence roles |
| Containers: request path | 2 | Load balancer → task containers (`container_definitions`) → stores the task role can reach |
| Containers: background jobs | 2 | Each function, its trigger and schedule, the stores its own role can reach |
| Deployment | Deployment | Region → VPC → subnets → services; every arrow is a security-group flow |
| Components: one per function | 3 | The function's handler source, parsed with Python's `ast` |
| Components: one per descriptor | 3 | A checked-in descriptor, for containers built elsewhere |
| Not decomposed | 3 | Every container with no component view, and why |

After those come the supplementary views (data and secrets access, security groups,
observability, module dependencies) and the boundary reference table (FedRAMP SC-7). The
Markdown labels every supplementary view as one.

## 2. How it is built

### The pipeline

```
terraform show -json  ──►  generate_diagrams.py  ──►  docs/c4/<pattern>-architecture.md
   (state or plan)              │                     oscal/boundary/<pattern>-boundary.json
                                └─ --strict-coverage: exit 3 on an unplaceable resource type
```

Terraform's JSON is the only input. Nothing is drawn from a hand-maintained inventory, and
the output is never edited, so the diagram can't drift from what's deployed. The one
exception is a component descriptor, which is reviewed and dated (section 5.3).

### Inside the generator

The passes run in this order in `main()`:

1. **Parse and extract.** `parse_state` accepts state or plan JSON, and
   `extract_resources` walks every module into a flat list of `Resource(module, type,
   name, values, provider, mode)`. Data sources are kept, because enrichment reads them
   (for example, policy documents), but they are never drawn.
2. **Coverage.** Each managed type must be in `RESOURCE_REGISTRY` (category + label) or in
   `IGNORED_TYPES` (with a reason). Anything else is a gap: reported, and fatal under
   `--strict-coverage`.
3. **Enrichment.** This is the facts the views and edge labels need:
   - `extract_sg_flows`: security-group rules become directed flows with ports
   - `extract_listener_map`: load-balancer listeners and their TLS policy
   - `extract_datastore_tls`: TLS enforced at the store (for example, `rds.force_ssl`)
   - `extract_task_containers`: containers, ports and images from the task definition
   - `extract_iam_statements` / `role_statements`: which role can do what to which ARN
4. **Views.** One builder per view (`generate_c4_landscape`, `generate_c4_context`,
   `generate_c4_containers_request`, `generate_c4_containers_background`,
   `generate_c4_deployment`, `generate_c4_components`, then the supplementary ones). Each
   returns a Markdown section: heading, Mermaid block, legend table.
5. **Boundary.** `generate_boundary_reference` (the Markdown table) and
   `build_boundary_protection` (the JSON) share the same extracted edges.
6. **Assemble.** `assemble_document` joins the sections and adds the generated-on
   footer. That footer is the only part of the output that changes between identical
   runs.

### Design rules, and why

| Rule | Why |
| --- | --- |
| State is the only source | A diagram drawn from memory drifts silently. One drawn from state is wrong only when the deployment is |
| Deterministic output | The committed file's diff is the review: a change in it means a change in the deployment |
| Every type drawn or explicitly ignored | Without the gate, a new service is simply absent and nobody notices |
| No account ids, real ARNs or regions in text | The output is committed and may be published. `c4_text` and `template_arn` scrub them |
| A legend table after every C4 view | Mermaid's C4 renderer draws no legend |
| Small views, declared tier by tier | Mermaid's C4 renderer has no collision avoidance (section 6) |
| Collapse high-cardinality groups | More than three alarms, secrets, records or keys become one `Noun (N)` node. The boundary table still lists each |
| An edge is drawn only where the network or IAM permits it | A diagram that shows a path that can't exist is worse than none |

## 3. Wiring it into a pipeline

The generator is plain Python 3 with one optional dependency (PyYAML, for descriptors). It
runs anywhere Terraform runs. A pipeline needs three jobs:

| Job | When | Does |
| --- | --- | --- |
| **Preview + coverage gate** | Every merge/pull request | `terraform plan -out=tfplan`, `terraform show -json tfplan`, run the generator with `--strict-coverage` (**blocking**), and publish the preview to reviewers |
| **Regenerate + commit** | After a successful apply on the default branch | `terraform show -json` (stdout only), run the generator **without** `--strict-coverage`, commit `docs/c4/` and `oscal/boundary/` with a bot identity and a skip-CI marker |
| **Boundary into the SSP** (optional) | Compliance pipeline | Feed `--boundary-json` output to the SSP assembly (see reading-the-diagrams.md) |

Rules that apply on any CI system:

- **Capture stdout only.** `terraform show -json 2>/dev/null > state.json`, then check it
  parses and isn't empty before generating. Provider or backend warnings on stderr would
  otherwise corrupt the JSON. With nothing to draw, the generator fails rather than
  committing an empty diagram.
- **The gate blocks before merge, never after.** Post-apply, a diagram gap must not turn
  a successful deploy red. That's why the post-apply job omits `--strict-coverage`.
- **The commit must not trigger another pipeline.** Use the CI system's skip marker, and
  commit with a dedicated bot identity that has write access to the default branch only
  through the mechanism your branch protection allows.
- **Treat the JSON as secret.** State contains sensitive values in cleartext. Keep it in a
  temp path, never upload it as an artifact, and never print it.

### GitHub Actions (this repository)

- `plan-on-push.yml`: the "Generate Diagram Preview" step (writes to the job summary with
  `--github-step-summary`) and the blocking "Diagram coverage gate" step.
- `deploy-on-merge.yml`: "Export Terraform State JSON", "Generate Architecture
  Diagrams", and the diagram-bot commit (a GitHub App token, `[skip ci]`).

### GitLab CI

The same three jobs map directly:
- Preview + gate run in a merge request pipeline (`rules: - if: $CI_PIPELINE_SOURCE ==
  "merge_request_event"`). The preview is exposed as a job artifact or posted as an MR
  note.
- Regenerate + commit run in a default-branch pipeline after the apply job. They push with
  a project access token, using a `[skip ci]` commit message or `-o ci.skip`.
- GitLab renders Mermaid in Markdown. Check the C4 diagram types on your GitLab version,
  because Mermaid still marks C4 as experimental.

An includable `.gitlab-ci.yml` template is tracked in #804.

## 4. Building and previewing locally

```bash
# From a Terraform directory (current state; never runs plan or apply)
scripts/c4/preview.sh --tf-dir AWS/ECS --diff

# From a saved plan, before you push. Pass the same -var / -var-file arguments
# your pipeline's plan job does (here: plan-on-push.yml); a bare plan will prompt
# for or default them, and preview the wrong thing.
terraform -chdir=AWS/ECS plan -out=tfplan <your pipeline's -var/-var-file args>
scripts/c4/preview.sh --tf-dir AWS/ECS --plan-file tfplan --diff --render

# From a dump someone handed you
scripts/c4/preview.sh --state-json show.json --pattern ecs --out /tmp/c4 --boundary
```

| Flag | Effect |
| --- | --- |
| `--diff` | Diffs against the committed `docs/c4/<pattern>-architecture.md`, ignoring the footer timestamp. Shows exactly what your change will do to the diagram |
| `--render` | Renders every Mermaid block to SVG with a pinned `@mermaid-js/mermaid-cli` (via `npx`; the first run downloads it and a headless Chromium). Exits 4 on a block that doesn't parse |
| `--boundary` | Also writes the boundary JSON |
| `--no-strict` | Skips the coverage gate (the post-apply behaviour) |

Exit codes: 0 ok, 1 usage or input error, 3 coverage gap, 4 render failure. The dump goes
to a private temp directory that's removed on every exit path.

Two things a local run doesn't reproduce exactly:
- **Rendering.** GitHub and GitLab each ship their own Mermaid build, so a block that
  renders with the pinned CLI can still lay out differently there. Check the pushed file
  in the browser for layout. `--render` is for syntax.
- **Descriptors without PyYAML.** If PyYAML is missing, descriptors are skipped (the
  script warns), so Level 3 descriptor views are missing from the preview.

In this repository, a local `terraform plan` in `AWS/ECS` rewrites the tracked Lambda
zips (#779). Restore them (`git restore AWS/ECS/modules/lambda/.build`) before you
commit.

Running the generator directly:

```bash
terraform -chdir=AWS/ECS show -json 2>/dev/null > /tmp/show.json
python3 scripts/c4/generate_diagrams.py --state-json /tmp/show.json \
  --output /tmp/ecs-architecture.md --strict-coverage
rm /tmp/show.json
```

Tests: `python3 -m pytest scripts/c4/tests/ -q`.

## 5. Maintaining it

### 5.1 A new resource type

A PR adding a resource type nobody has placed fails the coverage gate:

```
Coverage: 1 unregistered resource type(s): aws_made_up_service (2)
  Register each in RESOURCE_REGISTRY, or add it to IGNORED_TYPES with a reason.
```

Decide which it is:

- **A thing in itself** (a service, a store, a function): add it to `RESOURCE_REGISTRY`
  with a category and a label template (`{field}` is filled from the resource's
  values), for example `"aws_glue_catalog_table": ("data", "Glue Table {name}")`. The
  category must be one of `CATEGORY_ORDER`. If it belongs
  in a C4 view, extend that view's builder, and add a test in
  `scripts/c4/tests/test_generate_diagrams.py`.
- **Configuration of something already drawn** (a permission, an attachment, a rule):
  add it to `IGNORED_TYPES` with a reason that names the parent. The tests require a
  non-empty reason, and forbid a type from being both registered and ignored.

Never silence the gate by dropping `--strict-coverage` from the PR job.

### 5.2 A new function (Level 3 from source)

Nothing to do if its handler lives where the generator looks
(`AWS/**/modules/lambda/scripts/<module>.py`, found from the function's `handler`).
The parser makes:
- each top-level function a component
- each call between those functions a relationship
- each boto3 client or literal `https://` host a function uses an edge leaving the
  container

It can't attribute a client passed in as an argument, because the source doesn't say
which service it is. It also doesn't follow imports into other modules. When the handler
lives elsewhere, the function is listed under "Not decomposed" with the reason, rather
than drawn wrong.

Adopting the generator? Point `_find_handler_source` at your function source layout, and
replace `_CROSS_REPO_OWNERS` (containers whose source lives in another repository) with
your own, or empty it.

### 5.3 Component descriptors (Level 3 for containers built elsewhere)

Use a descriptor when a container's source isn't in this repository: a third-party
image, or one built and signed by another pipeline. Fields are documented in
[reading-the-diagrams.md](reading-the-diagrams.md#component-descriptors-docsc4componentsyml).

- **Write it against a tag.** Read the shipped configuration at the exact image tag
  (`source_ref`), not a local copy that may have drifted.
- **On every image bump**, re-read the configuration at the new tag, update
  `image_tag`, the components and the relationships, then set `reviewed_by`,
  `reviewed_date` and a `next_review_date`. A descriptor with no reviewer, or past its
  review date, shows a warning in the diagram. An automatic check against the deployed
  tag is tracked in #802.
- A descriptor whose `container` matches nothing deployed is reported as a warning
  during generation.

### 5.4 Regenerating after a generator change

Run `scripts/c4/preview.sh --tf-dir <dir> --diff` and read the diff. A generator change
should only change what it set out to. Unrelated churn usually means lost determinism:
a set iterated without sorting, or a value that comes from the clock.

## 6. Keeping the diagrams sharp and C4-correct

### What belongs at each level

| Level | Allowed elements | Must not contain |
| --- | --- | --- |
| Context (1) | `Person`, `System`, `System_Ext` (and `_Ext`/`Db` variants) | Containers, components, infrastructure |
| Container (2) | `Container`, `ContainerDb`, `ContainerQueue` inside one `System_Boundary`, plus the people and external systems they talk to | Components; infrastructure such as subnets or security groups |
| Component (3) | `Component` (and `Db`/`Queue` variants) inside one `Container_Boundary`, plus the containers and systems they touch | Other containers' components |
| Deployment | `Deployment_Node` nesting, with containers placed in nodes | Relationships that the network doesn't permit |

Every relationship carries a description and a technology (a port and protocol, or an
IAM action). Every element carries a description, and containers and components carry a
technology. Supplementary views that aren't a C4 level say so in their heading.
Automated checks for all of this are tracked in #803.

### Readability

Mermaid's C4 renderer places shapes on a grid in declaration order, about two per row,
with no collision avoidance. So:

- **Keep a view to about twelve elements.** Past that, split it by concern, as the
  container level is split into the request path and background jobs, rather than
  shrinking text.
- **Declare tier by tier** (people, edge, application, data). Declaration order is
  layout order.
- **Collapse repeats** with `collapse_group` instead of drawing ten identical boxes.
- **Keep labels short.** `_short()` truncates descriptions. Detail belongs in the legend,
  the boundary table or the Terraform.

### Mermaid C4 limits we work around

| Limit | Workaround in the generator |
| --- | --- |
| No legend | A legend table follows each C4 view |
| `<...>` in text is stripped as HTML | Placeholders are `[account]`, never `<account>` |
| `Rel` from a `Deployment_Node` crashes the renderer | Outbound flows start at the task ENI element inside the node |
| A double quote ends a macro argument | `c4_text` replaces it, and strips control and ANSI characters |
| `UpdateLayoutConfig` / `c4ShapeInRow` barely changes the layout | Split the view instead |

## 7. Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `no resources found in state JSON` | Empty or failed `terraform show` capture, or wrong directory | Check the capture is stdout only and `terraform init` has run. Use `--allow-empty` only for a genuinely empty workspace |
| `not valid JSON` from the preview | A warning reached stdout, or the file is plan text rather than JSON | Re-capture with `2>/dev/null`, and use `show -json`, not `plan` output |
| Coverage gate fails on a PR | A new resource type | Section 5.1 |
| A view renders on one machine but not on GitHub/GitLab | Different Mermaid builds | Simplify the construct, then check the pushed file in the browser |
| A view is an unreadable tangle | Too many elements in one view | Split it (section 6) |
| The diff shows unrelated changes | Lost determinism, or the live state really changed (for example, a hibernated environment shows desired count 0) | Diff twice against the same input to tell them apart |
| Level 3 descriptor views missing | PyYAML not installed | `python3 -m pip install pyyaml` |
| The post-deploy commit never lands | The bot can't push, or the commit triggered nothing because nothing changed | Check the bot token step; "No diagram changes" in the log is a normal no-op |
