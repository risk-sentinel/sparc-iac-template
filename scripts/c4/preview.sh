#!/usr/bin/env bash
# Preview the generated C4 architecture diagrams locally (#800).
#
# Runs scripts/c4/generate_diagrams.py the way CI does, against a
# `terraform show -json` dump or a Terraform directory, and writes the result to
# a scratch directory. The committed diagrams under docs/c4/ are never touched.
#
# Usage:
#   scripts/c4/preview.sh --state-json FILE [options]
#   scripts/c4/preview.sh --tf-dir DIR [--plan-file FILE] [options]
#
# Options:
#   --state-json FILE  An existing `terraform show -json` dump (state or plan).
#   --tf-dir DIR       Run `terraform show -json` in DIR (current state).
#   --plan-file FILE   With --tf-dir: show this saved plan instead of the state.
#                      The script never runs `plan` or `apply` itself.
#   --pattern NAME     ecs | ec2 | azure-vm (auto-detected when omitted).
#   --out DIR          Where to write the preview (default: a new temp dir).
#   --boundary         Also write the boundary-protection JSON.
#   --render           Render every Mermaid block to SVG with a pinned
#                      mermaid-cli (needs Node/npx). Fails on a block that
#                      does not parse.
#   --diff             Diff the preview against the committed diagram,
#                      ignoring the generated-on timestamp. Informational.
#   --no-strict        Skip the coverage gate (the post-deploy behaviour).
#                      By default an unplaceable resource type fails, as on PRs.
#   -h, --help         Show this help.
#
# Exit codes: 0 ok, 1 usage or input error, 3 coverage gap, 4 render failure.
#
# The dump can contain sensitive values (state holds secrets in cleartext). It
# is written to a private temp directory that is removed on every exit path,
# and it is never printed. The generated Markdown carries no account ids or
# real ARNs. See docs/c4/maintainer-runbook.md.

set -euo pipefail

# Pinned so a render result means the same thing on every machine. GitHub's and
# GitLab's own Mermaid builds can differ from this; see the runbook.
MERMAID_CLI_VERSION="12.0.0"
TIMESTAMP_LINE='Auto-generated from Terraform state on'

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
GENERATOR="$REPO_ROOT/scripts/c4/generate_diagrams.py"

usage() {
  sed -n '2,/^$/p' "${BASH_SOURCE[0]}" | sed -e 's/^# \{0,1\}//'
}

die() {
  echo "preview: $*" >&2
  exit 1
}

state_json=""
tf_dir=""
plan_file=""
pattern=""
out_dir=""
boundary=0
render=0
do_diff=0
strict=1

while [[ $# -gt 0 ]]; do
  case "$1" in
    --state-json) [[ $# -ge 2 ]] || die "--state-json needs a file"; state_json="$2"; shift 2 ;;
    --tf-dir)     [[ $# -ge 2 ]] || die "--tf-dir needs a directory"; tf_dir="$2"; shift 2 ;;
    --plan-file)  [[ $# -ge 2 ]] || die "--plan-file needs a file"; plan_file="$2"; shift 2 ;;
    --pattern)    [[ $# -ge 2 ]] || die "--pattern needs a value"; pattern="$2"; shift 2 ;;
    --out)        [[ $# -ge 2 ]] || die "--out needs a directory"; out_dir="$2"; shift 2 ;;
    --boundary)   boundary=1; shift ;;
    --render)     render=1; shift ;;
    --diff)       do_diff=1; shift ;;
    --no-strict)  strict=0; shift ;;
    -h|--help)    usage; exit 0 ;;
    *)            die "unknown argument: $1 (see --help)" ;;
  esac
done

if [[ -n "$state_json" ]] && [[ -n "$tf_dir" ]]; then
  die "give --state-json or --tf-dir, not both"
fi
if [[ -z "$state_json" ]] && [[ -z "$tf_dir" ]]; then
  die "give --state-json FILE or --tf-dir DIR (see --help)"
fi
if [[ -n "$plan_file" ]] && [[ -z "$tf_dir" ]]; then
  die "--plan-file only applies with --tf-dir"
fi
case "$pattern" in
  ""|ecs|ec2|azure-vm) ;;
  *) die "--pattern must be ecs, ec2 or azure-vm" ;;
esac

command -v python3 >/dev/null 2>&1 || die "python3 is required"
if ! python3 -c 'import yaml' >/dev/null 2>&1; then
  echo "preview: warning: PyYAML is not installed, so the component descriptors" \
       "(docs/c4/components/) are skipped and the preview will differ from CI" >&2
fi

# Private scratch space for the dump; removed however the script exits.
work="$(mktemp -d "${TMPDIR:-/tmp}/c4-preview-work.XXXXXX")"
chmod 700 "$work"
trap 'rm -rf "$work"' EXIT

if [[ -n "$tf_dir" ]]; then
  [[ -d "$tf_dir" ]] || die "no such directory: $tf_dir"
  command -v terraform >/dev/null 2>&1 || die "terraform is required with --tf-dir"
  dump="$work/show.json"
  show_args=(show -json -no-color)
  [[ -n "$plan_file" ]] && show_args+=("$plan_file")
  # stdout only: provider and backend warnings on stderr must not reach the JSON.
  if ! terraform -chdir="$tf_dir" "${show_args[@]}" >"$dump" 2>"$work/show.err"; then
    cat "$work/show.err" >&2
    die "terraform show failed in $tf_dir"
  fi
else
  [[ -f "$state_json" ]] || die "no such file: $state_json"
  dump="$state_json"
fi

if ! python3 -c 'import json, sys; json.load(open(sys.argv[1]))' "$dump" >/dev/null 2>&1; then
  die "not valid JSON: the input must be \`terraform show -json\` output"
fi

if [[ -z "$out_dir" ]]; then
  out_dir="$(mktemp -d "${TMPDIR:-/tmp}/c4-preview.XXXXXX")"
else
  mkdir -p "$out_dir"
fi
out_md="$out_dir/${pattern:-ecs}-architecture.md"

gen_args=(--state-json "$dump" --output "$out_md")
[[ -n "$pattern" ]] && gen_args+=(--pattern "$pattern")
[[ "$boundary" -eq 1 ]] && gen_args+=(--boundary-json "$out_dir/${pattern:-ecs}-boundary.json")
[[ "$strict" -eq 1 ]] && gen_args+=(--strict-coverage)

set +e
python3 "$GENERATOR" "${gen_args[@]}"
rc=$?
set -e
if [[ "$rc" -eq 3 ]]; then
  echo "preview: coverage gate failed: a resource type above is neither drawn nor" \
       "in IGNORED_TYPES (scripts/c4/generate_diagrams.py). This fails the PR check too." >&2
  exit 3
elif [[ "$rc" -ne 0 ]]; then
  echo "preview: generator exited $rc" >&2
  exit "$rc"
fi

echo "preview: wrote $out_md"
[[ "$boundary" -eq 1 ]] && echo "preview: wrote $out_dir/${pattern:-ecs}-boundary.json"

if [[ "$do_diff" -eq 1 ]]; then
  committed="$REPO_ROOT/docs/c4/${pattern:-ecs}-architecture.md"
  if [[ ! -f "$committed" ]]; then
    echo "preview: --diff: no committed diagram at docs/c4/${pattern:-ecs}-architecture.md"
  elif diff -u --label "committed docs/c4/${pattern:-ecs}-architecture.md" --label "preview" \
         <(grep -v "$TIMESTAMP_LINE" "$committed") \
         <(grep -v "$TIMESTAMP_LINE" "$out_md"); then
    echo "preview: --diff: identical to the committed diagram (timestamp ignored)"
  fi
fi

if [[ "$render" -eq 1 ]]; then
  command -v npx >/dev/null 2>&1 || die "--render needs Node.js (npx)"
  render_dir="$out_dir/rendered"
  mkdir -p "$render_dir"
  mmdc_args=(-i "$out_md" -o "$render_dir/$(basename "$out_md")" -q)
  # Chromium refuses to start sandboxed as root, which is the norm in containers.
  if [[ "$(id -u)" -eq 0 ]]; then
    printf '{"args":["--no-sandbox"]}\n' >"$work/puppeteer.json"
    mmdc_args+=(-p "$work/puppeteer.json")
  fi
  if ! npx --yes "@mermaid-js/mermaid-cli@${MERMAID_CLI_VERSION}" "${mmdc_args[@]}"; then
    echo "preview: render failed: a Mermaid block above does not parse" \
         "(mermaid-cli ${MERMAID_CLI_VERSION})" >&2
    exit 4
  fi
  echo "preview: rendered SVGs in $render_dir"
fi
