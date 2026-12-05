#!/usr/bin/env python3
"""Render `terraform output -json` as a Markdown table for a job summary.

Safe by default (#788): a sensitive output is listed by name with its value
withheld. `terraform output -json` returns sensitive values in cleartext and
only marks them `"sensitive": true`, and GitHub does not mask Terraform output
values, so any summary built straight from that JSON publishes them to every
reader of the run. Every workflow that summarises outputs should go through
this script instead of an inline jq filter.

Also renders maps and lists (an inline `select(type == "string")` filter
silently drops them, including the role-ARN maps teams copy into secrets) and
can redact 12-digit account ids for summaries that will be shared.

Usage:
    terraform output -json | python3 scripts/terraform_output_summary.py \\
        --title "ECS Deploy" >> "$GITHUB_STEP_SUMMARY"

Options:
    --title TEXT           Heading for the section (a level-2 heading).
    --redact-account-ids   Replace 12-digit account ids with [account]. Off by
                           default, because people copy ARNs from this table
                           into repository secrets.

Exit status: 0 on success; 1 if stdin is not a `terraform output -json` object,
so a broken capture is loud rather than an empty table.
"""

from __future__ import annotations

import argparse
import json
import re
import sys

WITHHELD = "*sensitive: value not shown*"
_ACCOUNT_ID = re.compile(r"(?<!\d)\d{12}(?!\d)")


def _cell(text, redact):
    """Make text safe for one Markdown table cell."""
    text = str(text)
    if redact:
        text = _ACCOUNT_ID.sub("[account]", text)
    return text.replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def render_value(value, redact=False):
    """One output value as table-cell Markdown. Maps and lists become <br> lines."""
    if value is None:
        return "—"
    if isinstance(value, bool):
        return f"`{str(value).lower()}`"
    if isinstance(value, (str, int, float)):
        return f"`{_cell(value, redact)}`" if value != "" else "—"
    if isinstance(value, dict):
        if not value:
            return "—"
        return "<br>".join(f"{_cell(k, redact)}: `{_cell(json.dumps(v) if not isinstance(v, str) else v, redact)}`"
                           for k, v in sorted(value.items()))
    if isinstance(value, list):
        if not value:
            return "—"
        return "<br>".join(f"`{_cell(json.dumps(v) if not isinstance(v, str) else v, redact)}`" for v in value)
    return f"`{_cell(json.dumps(value), redact)}`"


def render(outputs, title=None, redact=False):
    """The Markdown section for a parsed `terraform output -json` document."""
    lines = []
    if title:
        lines += [f"## {title}", ""]
    if not outputs:
        lines.append("_No outputs._")
        return "\n".join(lines) + "\n"
    lines += ["| Output | Value |", "|---|---|"]
    for name in sorted(outputs):
        entry = outputs[name] if isinstance(outputs[name], dict) else {"value": outputs[name]}
        if entry.get("sensitive"):
            shown = WITHHELD
        else:
            shown = render_value(entry.get("value"), redact)
        lines.append(f"| `{_cell(name, False)}` | {shown} |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--title")
    parser.add_argument("--redact-account-ids", action="store_true")
    args = parser.parse_args(argv)

    raw = sys.stdin.read()
    try:
        outputs = json.loads(raw) if raw.strip() else None
    except json.JSONDecodeError as exc:
        print(f"::error::terraform output -json was not valid JSON: {exc}", file=sys.stderr)
        return 1
    if not isinstance(outputs, dict):
        print("::error::expected the JSON object `terraform output -json` prints", file=sys.stderr)
        return 1
    sys.stdout.write(render(outputs, title=args.title, redact=args.redact_account_ids))
    return 0


if __name__ == "__main__":
    sys.exit(main())
