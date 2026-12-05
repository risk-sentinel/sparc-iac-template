# C4 architecture diagrams

The architecture diagrams for this deployment, generated from Terraform state as native
Mermaid C4: landscape, context, containers, deployment and components. Every view is
derived from what's deployed, and every resource type is either drawn or excluded with a
reason, so the diagrams can't silently fall out of date.

| File | For |
| --- | --- |
| [ecs-architecture.md](ecs-architecture.md) | **The diagrams.** Regenerated and committed after every deploy. Don't edit by hand |
| [reading-the-diagrams.md](reading-the-diagrams.md) | Reading them: what each view and edge label means, the boundary table, descriptors |
| [maintainer-runbook.md](maintainer-runbook.md) | Building and maintaining them: how the generator works, wiring it into CI (GitHub, GitLab), local preview, adding resource types, keeping views C4-correct and readable |
| [components/](components/) | Level 3 descriptors for containers whose source isn't in this repository |

The tooling lives in [`scripts/c4/`](../../scripts/c4/). To see what a change will do to
the diagrams before you push:

```bash
scripts/c4/preview.sh --tf-dir AWS/ECS --diff
```
