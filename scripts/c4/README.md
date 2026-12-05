# C4 diagram tooling

| File | What it does |
| --- | --- |
| `generate_diagrams.py` | Turns `terraform show -json` (state or plan) into the C4 diagrams Markdown and, with `--boundary-json`, the boundary-protection JSON for the OSCAL SSP. `--strict-coverage` fails (exit 3) on a resource type it can't place |
| `preview.sh` | Runs the generator locally, as CI does, into a scratch directory. `--diff` against the committed diagram, `--render` to check every Mermaid block parses |
| `tests/` | `python3 -m pytest scripts/c4/tests/ -q` |

```bash
scripts/c4/preview.sh --tf-dir AWS/ECS --diff            # current state
scripts/c4/preview.sh --state-json show.json --render    # a dump, rendered to SVG
scripts/c4/preview.sh --help
```

Docs: [docs/c4/](../../docs/c4/README.md). Start with the
[maintainer runbook](../../docs/c4/maintainer-runbook.md) to change or extend the
generator.
