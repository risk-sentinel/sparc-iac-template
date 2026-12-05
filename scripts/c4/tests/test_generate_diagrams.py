"""Tests for the enrichment passes added to generate_diagrams.py (#286).

Covers ARN templating, IAM statement parsing/matching, TLS derivation,
container-definition parsing, group collapsing, the legacy-compatible
Connection namedtuple, and an end-to-end render of the enriched document.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import generate_diagrams as gd

_SCRIPT = Path(gd.__file__)
_FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _run(*args):
    """Run generate_diagrams.py as a subprocess; return CompletedProcess."""
    return subprocess.run(
        [sys.executable, str(_SCRIPT), *args],
        capture_output=True, text=True,
    )


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _resources(load_fixture):
    state = load_fixture("tfstate-ecs-minimal")
    return gd.extract_resources(state)


def _find(resources, rtype, name=None):
    for r in resources:
        if r.type == rtype and (name is None or r.name == name):
            return r
    raise AssertionError(f"resource {rtype}/{name} not found")


# ---------------------------------------------------------------------------
# ARN templating
# ---------------------------------------------------------------------------


def test_template_arn_strips_account_and_region():
    arn = "arn:aws:secretsmanager:us-east-1:123456789012:secret:example-db-EXAMPLE0001"
    out = gd.template_arn(arn)
    assert out == "arn:aws:secretsmanager:<region>:<account>:secret:example-db-EXAMPLE0001"
    assert "123456789012" not in out
    assert "us-east-1" not in out


def test_template_arn_leaves_s3_untouched():
    # S3 ARNs have no region/account segment.
    assert gd.template_arn("arn:aws:s3:::example-uploads") == "arn:aws:s3:::example-uploads"


def test_template_arn_does_not_clobber_12_digit_name():
    # A 12-digit run inside a resource name (not colon-anchored) must survive.
    arn = "arn:aws:s3:::bucket-123456789012-logs"
    assert gd.template_arn(arn) == "arn:aws:s3:::bucket-123456789012-logs"


def test_template_arn_passthrough_non_arn():
    assert gd.template_arn("not-an-arn") == "not-an-arn"
    assert gd.template_arn(None) is None


def test_abbreviate_arn():
    assert gd.abbreviate_arn(
        "arn:aws:secretsmanager:us-east-1:123456789012:secret:example-*"
    ) == "secret:example-*"
    assert gd.abbreviate_arn("arn:aws:s3:::example-uploads") == "example-uploads"


# ---------------------------------------------------------------------------
# IAM statement parsing & matching
# ---------------------------------------------------------------------------


def test_extract_iam_statements(load_fixture):
    stmts = gd.extract_iam_statements(_resources(load_fixture))
    assert len(stmts) == 1
    st = stmts[0]
    assert st["actions"] == ["secretsmanager:GetSecretValue"]
    assert st["resources"] == [
        "arn:aws:secretsmanager:<region>:<account>:secret:example-*"
    ]


def _stmt(policy):
    r = gd.Resource(module="iam", type="aws_iam_role_policy", name="p",
                    values={"policy": json.dumps(policy)}, provider="aws")
    return gd.extract_iam_statements([r])


def test_extract_iam_action_str_and_list_normalized():
    one = _stmt({"Statement": [{"Effect": "Allow", "Action": "s3:GetObject", "Resource": "*"}]})
    many = _stmt({"Statement": [{"Effect": "Allow",
                                 "Action": ["s3:GetObject", "s3:PutObject"], "Resource": "*"}]})
    assert one[0]["actions"] == ["s3:GetObject"]
    assert many[0]["actions"] == ["s3:GetObject", "s3:PutObject"]


def test_extract_iam_single_dict_statement_wrapped():
    out = _stmt({"Statement": {"Effect": "Allow", "Action": "s3:GetObject", "Resource": "*"}})
    assert len(out) == 1


def test_extract_iam_skips_deny_and_notaction():
    deny = _stmt({"Statement": [{"Effect": "Deny", "Action": "s3:*", "Resource": "*"}]})
    notaction = _stmt({"Statement": [{"Effect": "Allow", "NotAction": "s3:*", "Resource": "*"}]})
    assert deny == []
    assert notaction == []


def test_iam_summary_for_matches_wildcard_pattern(load_fixture):
    resources = _resources(load_fixture)
    secret = _find(resources, "aws_secretsmanager_secret")
    stmts = gd.extract_iam_statements(resources)
    action, tmpl, abbrev = gd.iam_summary_for(secret, stmts)
    assert action == "GetSecretValue"
    assert tmpl == "arn:aws:secretsmanager:<region>:<account>:secret:example-*"
    assert abbrev == "secret:example-db-EXAMPLE0001"


def test_iam_summary_for_prefers_service_over_wildcard_xray():
    # An xray:* grant on Resource "*" matches every ARN but must NOT be
    # attributed to a secret; the secretsmanager grant wins.
    secret = gd.Resource(
        "rds", "aws_secretsmanager_secret", "db",
        {"arn": "arn:aws:secretsmanager:us-east-1:123456789012:secret:example/db-EXAMPLE0008"},
        "aws")
    stmts = [
        {"actions": ["xray:PutTraceSegments", "xray:PutTelemetryRecords"],
         "resources": ["*"], "raw_resources": ["*"]},
        {"actions": ["secretsmanager:GetSecretValue"],
         "resources": ["arn:aws:secretsmanager:<region>:<account>:secret:example/db-EXAMPLE0008"],
         "raw_resources": ["arn:aws:secretsmanager:us-east-1:123456789012:secret:example/db-EXAMPLE0008"]},
    ]
    action, tmpl, _ = gd.iam_summary_for(secret, stmts)
    assert action == "GetSecretValue"
    assert "secretsmanager" in tmpl


def test_iam_summary_for_only_irrelevant_wildcard_returns_none():
    # If the ONLY match is an unrelated-service wildcard, report no grant
    # rather than a misleading one.
    secret = gd.Resource(
        "rds", "aws_secretsmanager_secret", "db",
        {"arn": "arn:aws:secretsmanager:us-east-1:123456789012:secret:example/db-X"}, "aws")
    stmts = [{"actions": ["xray:PutTraceSegments"], "resources": ["*"], "raw_resources": ["*"]}]
    assert gd.iam_summary_for(secret, stmts) == (None, None, None)


def test_iam_summary_for_prefers_specific_arn_over_wildcard():
    secret = gd.Resource(
        "rds", "aws_secretsmanager_secret", "db",
        {"arn": "arn:aws:secretsmanager:us-east-1:123456789012:secret:example/admin-EXAMPLE0006"}, "aws")
    stmts = [
        {"actions": ["secretsmanager:GetSecretValue"],
         "resources": ["arn:aws:secretsmanager:<region>:<account>:secret:sparc-*"],
         "raw_resources": ["arn:aws:secretsmanager:us-east-1:123456789012:secret:sparc-*"]},
        {"actions": ["secretsmanager:UpdateSecretVersionStage", "secretsmanager:PutSecretValue"],
         "resources": ["arn:aws:secretsmanager:<region>:<account>:secret:example/admin-EXAMPLE0006"],
         "raw_resources": ["arn:aws:secretsmanager:us-east-1:123456789012:secret:example/admin-EXAMPLE0006"]},
    ]
    action, tmpl, _ = gd.iam_summary_for(secret, stmts)
    # exact-ARN statement (specificity 2) beats the sparc-* wildcard (specificity 1)
    assert action == "UpdateSecretVersionStage +1"
    assert tmpl.endswith("admin-vilXwa")


def test_iam_summary_for_no_match_returns_none():
    target = gd.Resource(module="s3", type="aws_s3_bucket", name="other",
                         values={"arn": "arn:aws:s3:::unrelated"}, provider="aws")
    stmts = [{"actions": ["s3:GetObject"], "resources": ["arn:aws:s3:::sparc-*"],
              "raw_resources": ["arn:aws:s3:::sparc-*"]}]
    assert gd.iam_summary_for(target, stmts) == (None, None, None)


def test_arn_glob_match_star_matches_anything():
    assert gd._arn_glob_match("*", "arn:aws:s3:::anything")
    assert gd._arn_glob_match("arn:aws:s3:::sparc-*", "arn:aws:s3:::sparc-uploads")
    assert not gd._arn_glob_match("arn:aws:s3:::sparc-*", "arn:aws:s3:::other")


def test_shorten_actions():
    assert gd._shorten_actions(["secretsmanager:GetSecretValue"]) == "GetSecretValue"
    assert gd._shorten_actions(["s3:GetObject", "s3:PutObject", "s3:ListBucket"]) == "GetObject +2"
    assert gd._shorten_actions([]) is None


# ---------------------------------------------------------------------------
# TLS derivation
# ---------------------------------------------------------------------------


def test_extract_datastore_tls(load_fixture):
    resources = _resources(load_fixture)
    tls = gd.extract_datastore_tls(resources)
    rds = _find(resources, "aws_db_instance")
    redis = _find(resources, "aws_elasticache_replication_group")
    assert tls.get(gd.make_node_id(rds)) == "TLS"
    assert tls.get(gd.make_node_id(redis)) == "TLS"


def test_extract_datastore_tls_force_ssl_off():
    r_db = gd.Resource("rds", "aws_db_instance", "main",
                       {"id": "db", "parameter_group_name": "pg"}, "aws")
    r_pg = gd.Resource("rds", "aws_db_parameter_group", "main",
                       {"name": "pg", "parameter": [{"name": "rds.force_ssl", "value": "0"}]}, "aws")
    assert gd.extract_datastore_tls([r_db, r_pg]) == {}


def test_tls_from_ssl_policy():
    assert gd._tls_from_ssl_policy("ELBSecurityPolicy-TLS13-1-2-2021-06") == "TLS1.2+"
    assert gd._tls_from_ssl_policy("ELBSecurityPolicy-2016-08") == "TLS"
    assert gd._tls_from_ssl_policy("") is None
    assert gd._tls_from_ssl_policy(None) is None


def test_extract_listener_map_prefers_forward(load_fixture):
    resources = _resources(load_fixture)
    lmap = gd.extract_listener_map(resources)
    alb = _find(resources, "aws_lb")
    meta = lmap[gd.make_node_id(alb)]
    assert meta["port"] == 443
    assert meta["protocol"] == "HTTPS"
    assert meta["tls"] == "TLS1.2+"
    assert meta["is_forward"] is True


# ---------------------------------------------------------------------------
# Container-definition parsing
# ---------------------------------------------------------------------------


def test_extract_task_containers(load_fixture):
    containers = gd.extract_task_containers(_resources(load_fixture))
    names = {c["name"]: c for c in containers}
    assert "example-nginx" in names
    assert names["example-nginx"]["ports"] == [8080]
    assert names["example"]["ports"] == [3000]


def test_extract_task_containers_bad_json_falls_back():
    r = gd.Resource("ecs", "aws_ecs_task_definition", "main",
                    {"container_definitions": "{not valid json"}, "aws")
    assert gd.extract_task_containers([r]) == []


# ---------------------------------------------------------------------------
# SG flows & collapse
# ---------------------------------------------------------------------------


def test_extract_sg_flows(load_fixture):
    flows = gd.extract_sg_flows(_resources(load_fixture))
    # ecs ingress 8080 from alb; rds 5432 from ecs; redis 6379 from ecs
    assert flows[("sg-alb", "sg-ecs")]["port"] == "8080"
    assert flows[("sg-ecs", "sg-rds")]["port"] == "5432"
    assert flows[("sg-ecs", "sg-redis")]["port"] == "6379"


def test_collapse_group_collapses_when_numerous():
    rs = [gd.Resource("m", "aws_cloudwatch_metric_alarm", f"a{i}",
                      {"id": f"al-{i}", "alarm_name": f"alarm-{i}"}, "aws")
          for i in range(5)]
    nodes = gd.collapse_group(rs, "CloudWatch alarms")
    assert len(nodes) == 1
    assert nodes[0][1] == "CloudWatch alarms (5)"


def test_collapse_group_individual_when_few():
    rs = [gd.Resource("m", "aws_sns_topic", "t1", {"id": "s1", "name": "t1"}, "aws")]
    nodes = gd.collapse_group(rs, "SNS Topics")
    assert len(nodes) == 1
    assert nodes[0][1] != "SNS Topics (1)"


# ---------------------------------------------------------------------------
# Backward compatibility
# ---------------------------------------------------------------------------


def test_connection_legacy_positional_still_works():
    src = gd.Resource("m", "aws_security_group", "a", {"id": "sg-a"}, "aws")
    dst = gd.Resource("m", "aws_security_group", "b", {"id": "sg-b"}, "aws")
    c = gd.Connection(src, dst, ":443", "-->")
    assert c.port is None and c.iam_action is None and c.tls is None


# ---------------------------------------------------------------------------
# Edge-label helper
# ---------------------------------------------------------------------------


def test_edge_label_variants():
    assert gd._edge_label(protocol="HTTPS", port=443, tls="TLS1.2+") == "HTTPS:443 TLS1.2+"
    assert gd._edge_label(port=8080) == ":8080"
    assert gd._edge_label(action="GetSecretValue", arn_abbrev="secret:example-*") == \
        "GetSecretValue<br/>secret:example-*"
    assert gd._edge_label(fallback="HTTPS") == "HTTPS"


# ---------------------------------------------------------------------------
# End-to-end document render
# ---------------------------------------------------------------------------


def _render(load_fixture):
    resources = _resources(load_fixture)
    classified = gd.classify_resources(resources)
    connections = gd.detect_connections(resources)
    listener_map = gd.extract_listener_map(resources)
    datastore_tls = gd.extract_datastore_tls(resources)
    containers = gd.extract_task_containers(resources)
    iam = gd.extract_iam_statements(resources)
    role_stmts = gd.role_statements(resources)
    diagrams = [
        gd.generate_c4_context(resources, "ecs"),
        gd.generate_c4_containers_request(resources, "ecs", listener_map, containers,
                                          datastore_tls, role_stmts),
        gd.generate_c4_containers_background(resources, "ecs", role_stmts),
        gd.generate_data_access(resources, iam),
        gd.generate_network_topology(resources, connections, datastore_tls),
        gd.generate_observability(resources),
        gd.generate_boundary_reference(resources, connections, listener_map,
                                       datastore_tls, iam),
        gd.generate_module_dependency(resources),
    ]
    return gd.assemble_document(diagrams, "ecs", len(resources), len(connections))


def test_end_to_end_contains_enrichment(load_fixture):
    doc = _render(load_fixture)
    assert "## Containers: request path (C4 Level 2)" in doc
    assert "## Data & Secrets Access" in doc
    assert "## Boundary Reference (FedRAMP SC-7)" in doc
    assert "## Observability" in doc
    assert "HTTPS:443 TLS1.2+" in doc
    assert "PostgreSQL:5432 TLS" in doc
    assert "Redis:6379 TLS" in doc
    assert "GetSecretValue" in doc
    assert "<account>" in doc and "<region>" in doc
    assert "CloudWatch (5 alarms)" in doc


def test_end_to_end_never_leaks_account_number(load_fixture):
    doc = _render(load_fixture)
    assert "123456789012" not in doc


def test_boundary_reference_is_deterministic(load_fixture):
    resources = _resources(load_fixture)
    connections = gd.detect_connections(resources)
    lmap = gd.extract_listener_map(resources)
    tls = gd.extract_datastore_tls(resources)
    iam = gd.extract_iam_statements(resources)
    a = gd.generate_boundary_reference(resources, connections, lmap, tls, iam)
    b = gd.generate_boundary_reference(resources, connections, lmap, tls, iam)
    assert a == b
    assert a.startswith("## Boundary Reference (FedRAMP SC-7)")


# ---------------------------------------------------------------------------
# build_boundary_protection (Phase B / #347)
# ---------------------------------------------------------------------------


def _boundary(load_fixture):
    resources = _resources(load_fixture)
    return gd.build_boundary_protection(
        resources,
        gd.extract_listener_map(resources),
        gd.extract_datastore_tls(resources),
        gd.extract_task_containers(resources),
        gd.extract_iam_statements(resources),
    )


def _comp(boundary, key):
    for c in boundary["boundary-protection"]["components"]:
        if c["key"] == key:
            return c
    return None


def test_build_boundary_protection_protocols(load_fixture):
    b = _boundary(load_fixture)
    alb = _comp(b, "alb")
    assert alb["title-match"] == "Application Load Balancer"
    assert alb["protocols"][0] == {"name": "https", "transport": "TCP",
                                   "start": 443, "end": 443, "tls": "TLS1.2+"}
    assert _comp(b, "ecs")["protocols"][0]["start"] == 8080
    rds = _comp(b, "rds")["protocols"][0]
    assert rds["start"] == 5432 and rds["tls"] == "TLS"
    assert _comp(b, "redis")["protocols"][0]["start"] == 6379


def test_build_boundary_protection_access_grants(load_fixture):
    grants = _comp(_boundary(load_fixture), "ecs")["access-grants"]
    sm = [g for g in grants if g["to-title-match"] == "Secrets Manager"]
    assert sm and sm[0]["action"] == "GetSecretValue"
    assert sm[0]["arn"] == "arn:aws:secretsmanager:<region>:<account>:secret:example-*"


def test_build_boundary_protection_no_account_leak(load_fixture):
    assert "123456789012" not in json.dumps(_boundary(load_fixture))


def test_build_boundary_protection_deterministic(load_fixture):
    a = json.dumps(_boundary(load_fixture), sort_keys=True)
    b = json.dumps(_boundary(load_fixture), sort_keys=True)
    assert a == b


def test_build_boundary_protection_omits_absent_components():
    # No RDS / Redis / ALB in this resource set -> those keys absent.
    r = gd.Resource("ecs", "aws_ecs_service", "main", {"id": "svc"}, "aws")
    b = gd.build_boundary_protection([r], {}, {}, [], [])
    keys = {c["key"] for c in b["boundary-protection"]["components"]}
    assert keys == {"ecs"}


# ---------------------------------------------------------------------------
# Fail-loud on empty / invalid state (#358)
# ---------------------------------------------------------------------------


def test_empty_state_exits_nonzero(tmp_path):
    out = tmp_path / "o.md"
    r = _run("--state-json", str(_FIXTURES / "tfstate-empty.json"), "--output", str(out))
    assert r.returncode != 0
    assert "no resources found" in r.stderr.lower()
    assert not out.exists()  # refused to write an empty diagram


def test_empty_state_allow_empty_exits_zero(tmp_path):
    out = tmp_path / "o.md"
    r = _run("--state-json", str(_FIXTURES / "tfstate-empty.json"),
             "--output", str(out), "--allow-empty")
    assert r.returncode == 0


def test_invalid_json_exits_nonzero(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("Warning: deprecated parameter\n{ not json")
    r = _run("--state-json", str(bad), "--output", str(tmp_path / "o.md"))
    assert r.returncode != 0
    assert "not valid json" in r.stderr.lower()


def test_empty_file_exits_nonzero(tmp_path):
    empty = tmp_path / "empty.json"
    empty.write_text("")
    r = _run("--state-json", str(empty), "--output", str(tmp_path / "o.md"))
    assert r.returncode != 0
    assert "empty" in r.stderr.lower()


def test_valid_state_still_succeeds(tmp_path):
    out = tmp_path / "o.md"
    r = _run("--state-json", str(_FIXTURES / "tfstate-ecs-minimal.json"), "--output", str(out))
    assert r.returncode == 0, r.stderr
    assert out.exists()


# ---------------------------------------------------------------------------
# Coverage gate (#759): no managed resource type may vanish silently
# ---------------------------------------------------------------------------


def _state_with(*resources):
    """A minimal `terraform show -json` document holding the given resources."""
    return {"values": {"root_module": {"resources": [
        {"address": f"{t}.{n}", "mode": mode, "type": t, "name": n,
         "provider_name": "registry.terraform.io/hashicorp/aws", "values": {}}
        for (mode, t, n) in resources
    ]}}}


def test_unregistered_type_is_reported():
    res = gd.extract_resources(_state_with(
        ("managed", "aws_vpc", "main"),
        ("managed", "aws_made_up_service", "a"),
        ("managed", "aws_made_up_service", "b"),
    ))
    assert gd.unregistered_types(res) == {"aws_made_up_service": 2}


def test_ignored_and_data_types_are_not_gaps():
    res = gd.extract_resources(_state_with(
        ("managed", "aws_s3_object", "sql"),            # ignored, with a reason
        ("data", "aws_made_up_data_source", "lookup"),   # read, not deployed
    ))
    assert gd.unregistered_types(res) == {}


def test_every_ignored_type_has_a_reason_and_is_not_also_registered():
    for rtype, reason in gd.IGNORED_TYPES.items():
        assert reason and reason.strip(), f"{rtype} is ignored without a reason"
        assert rtype not in gd.RESOURCE_REGISTRY, f"{rtype} is both registered and ignored"


def test_strict_coverage_fails_before_writing_output(tmp_path):
    state = tmp_path / "state.json"
    state.write_text(json.dumps(_state_with(
        ("managed", "aws_vpc", "main"),
        ("managed", "aws_made_up_service", "a"),
    )))
    out = tmp_path / "diagram.md"
    proc = _run("--state-json", str(state), "--output", str(out), "--strict-coverage")
    assert proc.returncode == 3
    assert "aws_made_up_service" in proc.stdout
    assert not out.exists(), "a failed coverage gate must not leave a diagram behind"


def test_without_strict_a_gap_warns_and_still_writes(tmp_path):
    state = tmp_path / "state.json"
    state.write_text(json.dumps(_state_with(
        ("managed", "aws_vpc", "main"),
        ("managed", "aws_made_up_service", "a"),
    )))
    out = tmp_path / "diagram.md"
    proc = _run("--state-json", str(state), "--output", str(out))
    assert proc.returncode == 0
    assert "::warning::Diagram coverage" in proc.stdout
    assert out.exists()


# ---------------------------------------------------------------------------
# Native C4 (#759): conformance and escaping
# ---------------------------------------------------------------------------

import re as _re

_C4_BLOCK = _re.compile(r"```mermaid\n(C4\w+)\n(.*?)```\n\n(\| Element \| C4 type \| Meaning \|.*?)(?:\n\n|\Z)", _re.S)
_ELEMENT = _re.compile(r"^\s*(Container|ContainerDb)\((\w+), \"([^\"]*)\", \"([^\"]*)\"", _re.M)
_REL = _re.compile(r'^\s*Rel\((\w+), (\w+), "([^"]*)", "([^"]*)"\)', _re.M)


def _c4_blocks(doc):
    return _C4_BLOCK.findall(doc)


def test_l1_and_l2_are_native_c4_not_hand_rolled_graphs(load_fixture):
    doc = _render(load_fixture)
    kinds = [kind for kind, _body, _legend in _c4_blocks(doc)]
    assert "C4Context" in kinds and "C4Container" in kinds
    for heading in _re.findall(r"^## (.*C4 Level \d.*)$", doc, _re.M):
        section = doc.split(f"## {heading}", 1)[1].split("\n## ", 1)[0]
        assert "```mermaid\nC4" in section, f"{heading!r} is not a native C4 block"


def test_every_c4_view_has_a_title_and_a_legend(load_fixture):
    blocks = _c4_blocks(_render(load_fixture))
    assert blocks
    for kind, body, legend in blocks:
        assert _re.search(r"^\s*title \S", body, _re.M), f"{kind} has no title"
        assert legend.startswith("| Element | C4 type | Meaning |"), f"{kind} has no legend"


def test_every_container_and_rel_carries_a_technology(load_fixture):
    for _kind, body, _legend in _c4_blocks(_render(load_fixture)):
        for macro, alias, _label, tech in _ELEMENT.findall(body):
            assert tech.strip(), f"{macro} {alias} has no technology"
        for src, dst, _label, tech in _REL.findall(body):
            assert tech.strip(), f"Rel {src}->{dst} has no technology"


def test_rels_only_join_declared_elements(load_fixture):
    for _kind, body, _legend in _c4_blocks(_render(load_fixture)):
        declared = set(_re.findall(r"^\s*\w+\((\w+), \"", body, _re.M))
        for src, dst, _label, _tech in _REL.findall(body):
            assert src in declared and dst in declared, f"Rel {src}->{dst} joins an undeclared element"


def test_c4_text_neutralises_hostile_values():
    hostile = 'evil"name\x1b[31m red\x1b[0m\n\ttab\x07 bucket-123456789012-us-east-1'
    out = gd.c4_text(hostile)
    assert '"' not in out
    assert "\x1b" not in out and "\x07" not in out and "\n" not in out and "\t" not in out
    assert "123456789012" not in out and "[account]" in out
    assert "<" not in gd.c4_text("x-123456789012-y"), "angle brackets are stripped by Mermaid"


def test_c4_id_is_a_valid_alias():
    assert gd.c4_id("EventBridge rule") == "EventBridge_rule"
    assert gd.c4_id("9lives")[0].isalpha()


# ---------------------------------------------------------------------------
# Phase 3 (#759): Landscape and Deployment derivation
# ---------------------------------------------------------------------------


def _role(name, repo=None, purpose=None, sub=None):
    trust = {"Statement": [{"Principal": {"Federated": "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com"},
                            "Condition": {"StringLike": {"token.actions.githubusercontent.com:sub": sub or "x"}}}]}
    tags = {k: v for k, v in (("Repository", repo), ("Purpose", purpose)) if v}
    return gd.Resource("iam", "aws_iam_role", name,
                       {"name": name, "tags": tags, "assume_role_policy": json.dumps(trust)}, "aws")


def test_oidc_repos_reads_both_subject_forms_when_untagged():
    classic = _role("a", sub="repo:risk-sentinel/sparc-validate:*")
    immutable = _role("b", sub="repo:risk-sentinel@280524325/sparc-horizon@1377141605:ref:refs/heads/main")
    assert gd._oidc_repos(classic) == {"sparc-validate"}
    assert gd._oidc_repos(immutable) == {"sparc-horizon"}
    assert gd._oidc_repos(_role("c", repo="cis-docker-baseline")) == {"cis-docker-baseline"}


def test_landscape_groups_generic_fleet_and_keeps_bespoke_repos_separate():
    res = [
        _role("p1", repo="cis-docker-baseline", purpose="profile-evidence-emit"),
        _role("p2", repo="cis-aws-storage-baseline", purpose="profile-evidence-emit"),
        _role("p3", repo="cis-aws-storage-baseline", purpose="profile-compliance-scan"),
        _role("v1", repo="sparc-validate", purpose="evidence-store-read"),
    ]
    out = gd.generate_c4_landscape(res)
    assert "Evidence producer fleet (2 repositories)" in out
    assert 'System(repo_sparc_validate, "sparc-validate"' in out
    # the table enumerates every repository, grouped or not
    for repo in ("cis-docker-baseline", "cis-aws-storage-baseline", "sparc-validate"):
        assert f"| `{repo}` |" in out


def test_deployment_edges_come_only_from_security_group_flows():
    sg = lambda i, name, **kw: gd.Resource("net", "aws_security_group", name, {"id": i, "name": name, **kw}, "aws")
    res = [
        gd.Resource("net", "aws_vpc", "main", {"cidr_block": "10.0.0.0/16", "tags": {"Name": "v"}}, "aws"),
        gd.Resource("lb", "aws_lb", "main", {"security_groups": ["sg-alb"], "arn": "arn:aws:elasticloadbalancing:us-east-1:123456789012:loadbalancer/app/x/y"}, "aws"),
        gd.Resource("ecs", "aws_ecs_service", "main", {"name": "svc", "launch_type": "FARGATE", "desired_count": 1,
                    "network_configuration": [{"security_groups": ["sg-ecs"]}]}, "aws"),
        gd.Resource("rds", "aws_db_instance", "main", {"identifier": "db", "engine": "postgres", "port": 5432,
                    "vpc_security_group_ids": ["sg-rds"]}, "aws"),
        sg("sg-alb", "alb-sg"), sg("sg-rds", "rds-sg"),
        sg("sg-ecs", "ecs-sg", ingress=[{"from_port": 8080, "to_port": 8080, "protocol": "tcp", "security_groups": ["sg-alb"]}],
           egress=[{"from_port": 5432, "to_port": 5432, "protocol": "tcp", "security_groups": ["sg-rds"]}]),
    ]
    containers = [{"name": "nginx", "image": "nginx", "ports": [8080]}, {"name": "app", "image": "app", "ports": [3000]}]
    out = gd.generate_c4_deployment(res, "ecs", containers)
    rels = _REL.findall(out)
    assert ("alb", "d_task_nginx", "Connects to", "HTTP:8080") in rels, "inbound resolves by port to the listener"
    assert ("d_task_eni", "d_rds_aws_db_instance_main", "Connects to", "PostgreSQL:5432") in rels, \
        "outbound starts at the task ENI, not a guessed container"
    assert not any(src == "d_task_app" for src, *_ in rels), "no edge is attributed to a container without evidence"


# ---------------------------------------------------------------------------
# Phase 4 (#759): C4 Level 3
# ---------------------------------------------------------------------------


def _write(tmp_path, name, text):
    f = tmp_path / name
    f.write_text(text)
    return f


def test_lambda_analysis_attributes_only_what_source_shows(tmp_path):
    src = _write(tmp_path, "h.py", '''
import boto3, urllib.request
API = "https://api.example.org/v1"
s3 = boto3.client("s3")

def handler(event, context):
    _read()
    return _notify()

def _read():
    return s3.get_object(Bucket="b", Key="k")

def _notify():
    sns = boto3.client("sns")
    urllib.request.urlopen(API)

def _helper(client):
    return client.describe()   # a client passed in: not attributable
''')
    comps, entry = gd.analyze_lambda_source(src, "h.handler")
    assert entry == "handler"
    assert comps["handler"]["calls"] == {"_read", "_notify"}
    assert comps["_read"]["services"] == {"s3"}              # module-level client
    assert comps["_notify"]["services"] == {"sns"}           # client created here
    assert comps["_notify"]["hosts"] == {"api.example.org"}  # host via module constant
    assert comps["_helper"]["services"] == set(), "no service is guessed for a passed-in client"


def test_every_deployed_lambda_is_decomposed_or_listed(load_fixture):
    doc = _render(load_fixture)
    for r in gd.extract_resources(load_fixture("tfstate-ecs-minimal")):
        if r.type == "aws_lambda_function" and r.mode == "managed":
            name = r.values.get("function_name", r.name)
            assert f"## Components: {name} (C4 Level 3)" in doc or f"| `{name}` |" in doc


def test_descriptor_without_review_is_flagged():
    desc = {"container": "x", "reviewed_by": "", "next_review_date": "2000-01-01"}
    warnings = gd.descriptor_warnings(desc, today="2026-10-01")
    assert any("pending maintainer review" in w for w in warnings)
    assert any("overdue" in w for w in warnings)
    assert gd.descriptor_warnings({"container": "x", "reviewed_by": "@a",
                                   "next_review_date": "2099-01-01"}, today="2026-10-01") == []


def test_checked_in_descriptors_are_well_formed():
    descs = gd.load_descriptors()
    assert {"example-nginx", "example-heimdall"} <= set(descs)
    for name, d in descs.items():
        comps = {c["name"] for c in d["components"]}
        assert comps, f"{name} has no components"
        for c in d["components"]:
            assert c.get("technology"), f"{name}/{c['name']} has no technology"
        for rel in d.get("relationships") or []:
            assert rel["from"] in comps, f"{name}: relationship from unknown component {rel['from']!r}"
            assert rel.get("technology"), f"{name}: relationship without technology"


def test_nginx_to_heimdall_route_requires_the_enabling_command():
    def task(command):
        cd = [{"name": "nginx", "portMappings": [{"containerPort": 8080}], "command": command,
               "environment": [{"name": "NGINX_HOST", "value": "h.example.org"}]}]
        return [gd.Resource("ecs", "aws_ecs_task_definition", "t", {"container_definitions": json.dumps(cd)}, "aws")]
    enabled = ["sh", "-c", "envsubst < heimdall.conf.disabled > /etc/nginx/conf.d/heimdall.conf && nginx"]
    assert gd._heimdall_route(task(enabled), "nginx") == "h.example.org"
    assert gd._heimdall_route(task(["nginx", "-g", "daemon off;"]), "nginx") is None
