#!/usr/bin/env python3
"""
Auto-generate Mermaid architecture diagrams from Terraform state JSON.

Parses `terraform show -json` (or `terraform show -json tfplan`) output and
produces a Markdown file containing C4-style Mermaid diagrams that reflect
the actual deployed infrastructure.

Usage:
    python3 scripts/c4/generate_diagrams.py \
        --state-json state.json \
        --output docs/c4/ecs-architecture.md \
        [--pattern ecs|ec2|azure-vm] \
        [--github-step-summary]
"""

import argparse
import ast
import json
import os
import re
import sys
from collections import defaultdict, namedtuple
from datetime import datetime, timezone
from pathlib import Path

# Mermaid syntax fragments reused across the diagram builders (S1192, #526).
_MERMAID_FENCE = "```mermaid"
_MERMAID_END = "    end"
_GRAPH_LR = "graph LR"

# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

# `mode` is "managed" or "data". Data sources stay in the list because the
# enrichment reads them (e.g. aws_iam_policy_document statements), but they are
# not deployed things, so the coverage gate ignores them (#759).
Resource = namedtuple(
    "Resource", ["module", "type", "name", "values", "provider", "mode"],
    defaults=["managed"],
)

# Connection carries the visual edge (src/dst/label/style) plus optional
# enrichment data used by the Boundary Reference table and labeled arrows.
# The trailing fields default to None so the legacy 4-arg positional form
# Connection(src, dst, label, style) keeps working at every existing call site.
Connection = namedtuple(
    "Connection",
    ["src", "dst", "label", "style", "port", "protocol", "tls",
     "src_sg", "dst_sg", "arn_template", "iam_action"],
    defaults=[None, None, None, None, None, None, None],
)

# ---------------------------------------------------------------------------
# Resource type registry — maps terraform type → (category, label_template)
#
# label_template may contain {field} placeholders resolved from resource values.
# ---------------------------------------------------------------------------

RESOURCE_REGISTRY = {
    # --- AWS: Networking ---
    "aws_vpc":                          ("networking", "VPC {cidr_block}"),
    "aws_subnet":                       ("networking", "Subnet {cidr_block}"),
    "aws_internet_gateway":             ("networking", "Internet Gateway"),
    "aws_nat_gateway":                  ("networking", "NAT Gateway"),
    "aws_route_table":                  ("networking", "Route Table"),
    "aws_route_table_association":      ("networking", "RT Association"),
    "aws_eip":                          ("networking", "Elastic IP"),
    # --- AWS: Security Groups ---
    "aws_security_group":               ("security_group", "SG: {name}"),
    "aws_security_group_rule":          ("security_group", "SG Rule"),
    # --- AWS: Load Balancer ---
    "aws_lb":                           ("lb", "ALB"),
    "aws_lb_target_group":              ("lb", "Target Group"),
    "aws_lb_listener":                  ("lb", "Listener :{port}"),
    "aws_lb_listener_rule":             ("lb", "Listener Rule"),
    # --- AWS: Compute (ECS) ---
    "aws_ecs_cluster":                  ("compute", "ECS Cluster"),
    "aws_ecs_service":                  ("compute", "ECS Service"),
    "aws_ecs_task_definition":          ("compute", "Fargate Task"),
    "aws_appautoscaling_target":        ("compute", "Autoscaling Target"),
    "aws_appautoscaling_policy":        ("compute", "Autoscaling Policy"),
    # --- AWS: Compute (EC2) ---
    "aws_instance":                     ("compute", "EC2 Instance"),
    "aws_launch_template":              ("compute", "Launch Template"),
    "aws_autoscaling_group":            ("compute", "ASG"),
    # --- AWS: Container Registry ---
    "aws_ecr_repository":               ("registry", "ECR {name}"),
    "aws_ecr_lifecycle_policy":         ("registry", "ECR Lifecycle"),
    # --- AWS: Data ---
    "aws_db_instance":                  ("data", "RDS {engine} {engine_version}"),
    "aws_db_subnet_group":              ("data", "DB Subnet Group"),
    "aws_db_parameter_group":           ("data", "DB Parameter Group"),
    "aws_rds_cluster":                  ("data", "Aurora Cluster"),
    "aws_elasticache_replication_group": ("data", "ElastiCache Redis"),
    "aws_elasticache_subnet_group":     ("data", "Cache Subnet Group"),
    "aws_elasticache_parameter_group":  ("data", "Cache Parameter Group"),  # EC2 pattern (#759)
    "aws_ebs_volume":                   ("data", "EBS Volume {size}GB"),    # EC2 pattern (#759)
    "aws_s3_bucket":                    ("data", "S3 {bucket}"),
    "aws_s3_bucket_versioning":         ("data", "S3 Versioning"),
    "aws_s3_bucket_server_side_encryption_configuration": ("data", "S3 Encryption"),
    "aws_s3_bucket_public_access_block": ("data", "S3 Public Block"),
    "aws_s3_bucket_policy":             ("data", "S3 Policy"),
    "aws_s3_bucket_logging":            ("data", "S3 Logging"),
    # --- AWS: Analytics (s3-write-metrics, #756) ---
    # The registry silently skips unregistered types, so a new service is absent
    # from the diagrams rather than flagged. These were missing after #756.
    "aws_glue_catalog_database":        ("data", "Glue DB {name}"),
    "aws_glue_catalog_table":           ("data", "Glue Table {name}"),
    "aws_athena_workgroup":             ("data", "Athena WG {name}"),
    # aws_athena_named_query and aws_s3_object are deliberately absent: nine
    # saved queries and their .sql objects are content, not architecture, and
    # would bury the components they run against.
    # --- AWS: Serverless and scheduling (#759) ---
    "aws_lambda_function":              ("compute", "Lambda {function_name}"),
    "aws_scheduler_schedule":           ("compute", "Schedule {name}"),
    "aws_cloudwatch_event_rule":        ("compute", "EventBridge Rule {name}"),
    "aws_ssm_document":                 ("compute", "SSM Document {name}"),
    "aws_serverlessapplicationrepository_cloudformation_stack": ("compute", "SAR Stack {name}"),
    # --- AWS: Messaging and email (#759) ---
    "aws_sqs_queue":                    ("messaging", "SQS {name}"),
    "aws_ses_domain_identity":          ("messaging", "SES Domain {domain}"),
    "aws_ses_email_identity":           ("messaging", "SES Identity"),
    "aws_ses_receipt_rule":             ("messaging", "SES Receipt Rule {name}"),
    # --- AWS: Edge protection and detection (#759) ---
    "aws_wafv2_web_acl":                ("lb", "WAF {name}"),
    "aws_guardduty_detector":           ("security", "GuardDuty"),
    "aws_inspector2_enabler":           ("security", "Inspector"),
    "aws_ecr_registry_scanning_configuration": ("registry", "ECR Scanning Config"),
    "aws_iam_user":                     ("security", "IAM User {name}"),
    "aws_default_security_group":       ("security_group", "Default SG (no rules)"),
    "aws_vpc_security_group_ingress_rule": ("security_group", "SG Rule"),
    "aws_vpc_security_group_egress_rule":  ("security_group", "SG Rule"),
    # --- AWS: Configuration monitoring (#597, #759) ---
    "aws_config_configuration_recorder": ("monitoring", "Config Recorder"),
    "aws_config_delivery_channel":      ("monitoring", "Config Delivery Channel"),
    "aws_config_conformance_pack":      ("monitoring", "Config Pack {name}"),
    "aws_cloudwatch_log_metric_filter": ("monitoring", "Metric Filter {name}"),
    "aws_cloudwatch_log_subscription_filter": ("monitoring", "Log Subscription {name}"),
    # --- AWS: Security / IAM ---
    "aws_iam_role":                     ("security", "IAM Role {name}"),
    "aws_iam_role_policy":              ("security", "IAM Policy"),
    "aws_iam_role_policy_attachment":   ("security", "IAM Attachment"),
    "aws_iam_policy":                   ("security", "IAM Policy {name}"),
    "aws_secretsmanager_secret":        ("security", "Secret {name}"),
    "aws_secretsmanager_secret_version": ("security", "Secret Version"),
    "aws_kms_key":                      ("security", "KMS Key"),
    "aws_kms_alias":                    ("security", "KMS Alias {name}"),
    "aws_acm_certificate":              ("security", "ACM Certificate"),
    "aws_acm_certificate_validation":   ("security", "ACM Validation"),
    # --- AWS: DNS ---
    "aws_route53_record":               ("dns", "DNS {name} ({type})"),
    "aws_route53_zone":                 ("dns", "Hosted Zone {name}"),
    # --- AWS: Monitoring ---
    "aws_cloudwatch_log_group":         ("monitoring", "Log Group {name}"),
    "aws_cloudwatch_metric_alarm":      ("monitoring", "Alarm {alarm_name}"),
    "aws_cloudwatch_dashboard":         ("monitoring", "Dashboard"),
    "aws_sns_topic":                    ("monitoring", "SNS {name}"),
    "aws_sns_topic_subscription":       ("monitoring", "SNS Subscription"),
    "aws_flow_log":                     ("monitoring", "VPC Flow Log"),
    # --- AWS: Logging ---
    "aws_cloudtrail":                   ("monitoring", "CloudTrail"),
    # --- Azure: Networking ---
    "azurerm_virtual_network":          ("networking", "VNet {address_space}"),
    "azurerm_subnet":                   ("networking", "Subnet {name}"),
    "azurerm_network_security_group":   ("security_group", "NSG {name}"),
    "azurerm_network_interface":        ("networking", "NIC"),
    "azurerm_public_ip":                ("networking", "Public IP"),
    # --- Azure: Load Balancer ---
    "azurerm_application_gateway":      ("lb", "App Gateway"),
    # --- Azure: Compute ---
    "azurerm_linux_virtual_machine":    ("compute", "VM {name}"),
    # --- Azure: Data ---
    "azurerm_postgresql_flexible_server": ("data", "PostgreSQL {name}"),
    "azurerm_redis_cache":              ("data", "Redis {name}"),
    "azurerm_storage_account":          ("data", "Storage {name}"),
    "azurerm_storage_container":        ("data", "Blob Container"),
    # --- Azure: Security ---
    "azurerm_key_vault":                ("security", "Key Vault {name}"),
    "azurerm_key_vault_secret":         ("security", "KV Secret"),
    # --- Azure: DNS ---
    "azurerm_dns_a_record":             ("dns", "DNS A {name}"),
    "azurerm_dns_cname_record":         ("dns", "DNS CNAME {name}"),
    # --- Azure: Monitoring ---
    "azurerm_monitor_metric_alert":     ("monitoring", "Alert {name}"),
    "azurerm_monitor_action_group":     ("monitoring", "Action Group"),
}

# Categories for the container diagram layout
CATEGORY_ORDER = [
    "networking", "lb", "compute", "registry", "data",
    "security", "security_group", "dns", "messaging", "monitoring",
]

CATEGORY_LABELS = {
    "networking":     "Networking",
    "lb":             "Load Balancing",
    "compute":        "Compute",
    "registry":       "Container Registry",
    "data":           "Data Stores",
    "security":       "Security & IAM",
    "security_group": "Security Groups",
    "dns":            "DNS",
    "messaging":      "Messaging & Email",
    "monitoring":     "Monitoring & Logging",
}

# Mermaid styles matching existing dark-theme convention
CATEGORY_STYLES = {
    "networking":     "fill:#2d4a1a,stroke:#3fb950,color:#c9d1d9",
    "lb":             "fill:#4a3a1a,stroke:#f0883e,color:#c9d1d9",
    "compute":        "fill:#1f3a5f,stroke:#58a6ff,color:#c9d1d9",
    "registry":       "fill:#1f3a5f,stroke:#58a6ff,color:#c9d1d9",
    "data":           "fill:#4a1a1a,stroke:#f85149,color:#c9d1d9",
    "security":       "fill:#2d333b,stroke:#f0883e,color:#c9d1d9",
    "security_group": "fill:#2d333b,stroke:#58a6ff,color:#c9d1d9",
    "dns":            "fill:#2d333b,stroke:#3fb950,color:#c9d1d9",
    "messaging":      "fill:#2d333b,stroke:#d29922,color:#c9d1d9",
    "monitoring":     "fill:#2d333b,stroke:#a371f7,color:#c9d1d9",
}

# Pattern display names
PATTERN_NAMES = {
    "ecs":      "ECS Fargate",
    "ec2":      "EC2",
    "azure-vm": "Azure VM",
}

# ---------------------------------------------------------------------------
# State parsing
# ---------------------------------------------------------------------------


def parse_state(path):
    """Load terraform show -json output.

    Fails loudly (non-zero exit) with a clear message rather than a bare
    traceback when the file is missing, empty, or not valid JSON — e.g. a
    truncated `terraform show -json` dump or stderr/warnings contaminating the
    capture (#358).
    """
    try:
        with open(path) as f:
            text = f.read()
    except OSError as e:
        print(f"ERROR: cannot read state JSON '{path}': {e}", file=sys.stderr)
        sys.exit(1)
    if not text.strip():
        print(f"ERROR: state JSON '{path}' is empty — "
              f"terraform show -json produced no output", file=sys.stderr)
        sys.exit(1)
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        print(f"ERROR: state JSON '{path}' is not valid JSON: {e} "
              f"(check for warnings/stderr leaking into the capture)", file=sys.stderr)
        sys.exit(1)


def extract_resources(state):
    """Flatten state JSON into a list of Resource namedtuples."""
    # Handle both terraform show -json (values) and terraform show -json tfplan (planned_values)
    if "planned_values" in state:
        root = state["planned_values"].get("root_module", {})
    elif "values" in state:
        root = state["values"].get("root_module", {})
    else:
        print("Warning: state JSON has neither 'values' nor 'planned_values'", file=sys.stderr)
        return []

    resources = []
    _collect_module_resources(root, "", resources)
    return resources


def _collect_module_resources(module_obj, module_prefix, out):
    """Recursively collect resources from a module and its children."""
    for r in module_obj.get("resources", []):
        provider = r.get("provider_name", r.get("provider", ""))
        out.append(Resource(
            module=module_prefix or "root",
            type=r["type"],
            name=r["name"],
            values=r.get("values", {}),
            provider=provider,
            mode=r.get("mode", "managed"),
        ))

    for child in module_obj.get("child_modules", []):
        child_addr = child.get("address", "")
        # address is like "module.networking" or "module.kms[0]"
        # Normalize to just the module name
        mod_name = child_addr.replace("module.", "").split("[")[0]
        if "." in mod_name:
            # nested module — keep full path
            mod_name = child_addr.replace("module.", "")
        _collect_module_resources(child, mod_name, out)


# ---------------------------------------------------------------------------
# Classification & connection detection
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Coverage gate (#759). Every managed resource type must be either registered
# above or listed here with a reason. Anything else is reported, and fails the
# run under --strict-coverage, so a new service can no longer vanish from the
# diagrams silently (how Glue and Athena went missing after #756). The reasons
# mirror oscal/inventory-map.yml's excludes: configuration or content of a
# parent that IS drawn, not a thing in itself.
# ---------------------------------------------------------------------------

IGNORED_TYPES = {
    # Wiring and configuration of a registered parent
    "aws_lambda_permission":            "invoke grant on a registered Lambda",
    "aws_lambda_function_event_invoke_config": "retry/DLQ settings of a registered Lambda",
    "aws_cloudwatch_event_target":      "target binding of a registered EventBridge rule",
    "aws_config_config_rule":           "rules are content of the Config recorder/conformance pack",
    "aws_config_configuration_recorder_status": "on/off state of the registered recorder",
    "aws_guardduty_detector_feature":   "feature toggle of the registered detector",
    "aws_iam_instance_profile":         "wrapper around a registered IAM role",
    "aws_iam_user_policy":              "inline policy of a registered IAM user",
    "aws_iam_access_key":               "credential of a registered IAM user",
    "aws_lb_listener_certificate":      "certificate binding of a registered listener",
    "aws_lb_target_group_attachment":   "binding of a registered instance to a registered target group",
    "aws_volume_attachment":            "binding of a registered EBS volume to a registered instance",
    "aws_s3_bucket_cors_configuration": "configuration of a registered bucket",
    "aws_s3_bucket_lifecycle_configuration": "configuration of a registered bucket",
    "aws_s3_bucket_object_lock_configuration": "configuration of a registered bucket",
    "aws_s3_bucket_ownership_controls": "configuration of a registered bucket",
    "aws_secretsmanager_secret_rotation": "rotation schedule of a registered secret",
    "aws_ses_domain_dkim":              "DNS verification of a registered SES domain",
    "aws_ses_domain_identity_verification": "verification state of a registered SES domain",
    "aws_ses_domain_mail_from":         "MAIL FROM setting of a registered SES domain",
    "aws_sns_topic_policy":             "resource policy of a registered topic",
    "aws_wafv2_web_acl_association":    "binding of the registered WAF to the ALB",
    "aws_wafv2_web_acl_logging_configuration": "logging setting of the registered WAF",
    # Content, not architecture
    "aws_athena_named_query":           "saved SQL; the workgroup is registered",
    "aws_s3_object":                    "objects are content; the bucket is registered",
    # Not cloud infrastructure
    # S2068 false positive: a Terraform resource type name, not a credential.
    "random_password":                  "generated value, not a deployed resource",  # NOSONAR S2068
    "random_id":                        "generated value, not a deployed resource",
    "random_string":                    "generated value, not a deployed resource",
    "null_resource":                    "local provisioner, not a deployed resource",
    "terraform_data":                   "local provisioner, not a deployed resource",
}


def unregistered_types(resources):
    """Managed resource types neither registered nor ignored, with counts.

    Data sources are excluded: they are read, not deployed.
    """
    counts = defaultdict(int)
    for r in resources:
        if r.mode != "managed":
            continue
        if r.type in RESOURCE_REGISTRY or r.type in IGNORED_TYPES:
            continue
        counts[r.type] += 1
    return dict(sorted(counts.items()))


def classify_resources(resources):
    """Group resources by category using the registry."""
    classified = defaultdict(list)
    for r in resources:
        entry = RESOURCE_REGISTRY.get(r.type)
        if entry:
            category = entry[0]
            classified[category].append(r)
        # Unregistered types are reported by unregistered_types() (#759).
    return dict(classified)


def make_label(resource):
    """Build a display label for a resource from the registry template."""
    entry = RESOURCE_REGISTRY.get(resource.type)
    if not entry:
        return f"{resource.type}.{resource.name}"
    template = entry[1]
    try:
        label = template.format(**resource.values)
    except (KeyError, IndexError):
        # Missing field in values — use template as-is, stripping placeholders
        import re
        label = re.sub(r"\{[^}]+\}", "", template).strip()
    # Truncate long labels
    if len(label) > 60:
        label = label[:57] + "..."
    return label


def make_node_id(resource):
    """Create a unique Mermaid node ID for a resource."""
    # Use module + type + name, sanitized for Mermaid
    raw = f"{resource.module}_{resource.type}_{resource.name}"
    return "".join(c if c.isalnum() else "_" for c in raw)


def detect_pattern(resources):
    """Auto-detect the infrastructure pattern from resource types."""
    types = {r.type for r in resources}
    if "aws_ecs_cluster" in types or "aws_ecs_service" in types:
        return "ecs"
    if "aws_instance" in types or "aws_launch_template" in types:
        return "ec2"
    if any(t.startswith("azurerm_") for t in types):
        return "azure-vm"
    # Default to checking provider
    providers = {r.provider for r in resources}
    if any("azure" in p for p in providers):
        return "azure-vm"
    return "ecs"  # fallback


def detect_connections(resources):  # NOSONAR S3776 (#526): inherent complexity in tested tooling; refactoring solely for the metric risks behavior change without benefit
    """Detect connections between resources by inspecting attribute values."""
    connections = []
    # Build lookup: resource id/arn → Resource
    id_to_resource = {}
    for r in resources:
        vals = r.values
        for key in ("id", "arn"):
            val = vals.get(key)
            if val and isinstance(val, str):
                id_to_resource[val] = r

    # Build module → resources mapping
    module_resources = defaultdict(list)
    for r in resources:
        module_resources[r.module].append(r)

    # Detect SG chain from security group rules
    sg_map = {}  # sg id → Resource
    for r in resources:
        if r.type == "aws_security_group":
            sg_id = r.values.get("id")
            if sg_id:
                sg_map[sg_id] = r

    for r in resources:
        if r.type == "aws_security_group":
            for direction in ("ingress", "egress"):
                rules = r.values.get(direction, [])
                if not isinstance(rules, list):
                    continue
                for rule in rules:
                    if not isinstance(rule, dict):
                        continue
                    src_sgs = rule.get("security_groups", [])
                    if not isinstance(src_sgs, list):
                        continue
                    port = rule.get("from_port", "?")
                    to_port = rule.get("to_port", "?")
                    port_label = str(port) if port == to_port else f"{port}-{to_port}"
                    proto = rule.get("protocol", "tcp")
                    for src_sg_id in src_sgs:
                        src_r = sg_map.get(src_sg_id)
                        if src_r and src_r is not r:  # skip self-referential rules
                            connections.append(Connection(
                                src=src_r, dst=r,
                                label=f":{port_label} {proto}",
                                style="-->",
                                port=port_label, protocol=proto,
                                src_sg=make_label(src_r), dst_sg=make_label(r),
                            ))

        # Detect SG rules as separate resources
        if r.type == "aws_security_group_rule":
            src_sg = r.values.get("source_security_group_id")
            dst_sg = r.values.get("security_group_id")
            if src_sg and dst_sg and src_sg in sg_map and dst_sg in sg_map and src_sg != dst_sg:
                port = r.values.get("from_port", "?")
                to_port = r.values.get("to_port", "?")
                port_label = str(port) if port == to_port else f"{port}-{to_port}"
                proto = r.values.get("protocol", "tcp")
                connections.append(Connection(
                    src=sg_map[src_sg], dst=sg_map[dst_sg],
                    label=f":{port_label}",
                    style="-->",
                    port=port_label, protocol=proto,
                    src_sg=make_label(sg_map[src_sg]), dst_sg=make_label(sg_map[dst_sg]),
                ))

    # Detect cross-module references via ARN/ID scanning
    for r in resources:
        _scan_values_for_refs(r, r.values, id_to_resource, connections)

    return _deduplicate_connections(connections)


def _scan_values_for_refs(source_resource, values, id_to_resource, connections):  # NOSONAR S3776 (#526): inherent complexity in tested tooling; refactoring solely for the metric risks behavior change without benefit
    """Scan resource values for ARN/ID references to other resources."""
    if not isinstance(values, dict):
        return
    for key, val in values.items():
        if key in ("id", "arn", "tags", "tags_all"):
            continue
        if isinstance(val, str) and val in id_to_resource:
            target = id_to_resource[val]
            if target.module != source_resource.module or target.name != source_resource.name:
                connections.append(Connection(
                    src=source_resource, dst=target,
                    label="", style="-->",
                ))
        elif isinstance(val, list):
            for item in val:
                if isinstance(item, str) and item in id_to_resource:
                    target = id_to_resource[item]
                    if target.module != source_resource.module:
                        connections.append(Connection(
                            src=source_resource, dst=target,
                            label="", style="-->",
                        ))
                elif isinstance(item, dict):
                    _scan_values_for_refs(source_resource, item, id_to_resource, connections)
        elif isinstance(val, dict):
            _scan_values_for_refs(source_resource, val, id_to_resource, connections)


def _deduplicate_connections(connections):
    """Remove duplicate connections (same src+dst pair)."""
    seen = set()
    deduped = []
    for c in connections:
        key = (make_node_id(c.src), make_node_id(c.dst))
        reverse_key = (key[1], key[0])
        if key not in seen and reverse_key not in seen:
            seen.add(key)
            deduped.append(c)
    return deduped


# ---------------------------------------------------------------------------
# Enrichment extraction — ports, protocols, TLS, ARN templates, IAM actions
#
# These pure functions derive the connection-level data points an architect or
# 3PAO auditor needs (SC-7 boundary protection) directly from the parsed state.
# Each returns a plain lookup dict so the diagram generators can join against
# them with graceful fallback when a data point is absent.
# ---------------------------------------------------------------------------

# arn:partition:service:region:account-id:resource — collapse the volatile
# account-id and region tokens to placeholders. Anchored on the surrounding
# colons so 12-digit substrings inside a resource name are never clobbered.
_ACCOUNT_RE = re.compile(r"(?<=:)\d{12}(?=:)")
_REGION_RE = re.compile(
    r"(?<=:)(us|eu|ap|sa|ca|me|af|il)-(north|south|east|west|central|northeast|"
    r"southeast|northwest|southwest)-\d(?=:)"
)


def template_arn(arn):
    """Replace account-id and region in an ARN with <account>/<region>."""
    if not isinstance(arn, str) or not arn.startswith("arn:"):
        return arn
    arn = _ACCOUNT_RE.sub("<account>", arn)
    arn = _REGION_RE.sub("<region>", arn)
    return arn


def abbreviate_arn(arn):
    """Short, account/region-free form for inline arrow labels.

    arn:aws:secretsmanager:us-east-1:123:secret:example-* -> secret:example-*
    arn:aws:s3:::example-uploads                          -> example-uploads
    """
    if not isinstance(arn, str) or not arn.startswith("arn:"):
        return arn
    parts = arn.split(":", 5)  # partition, service, region, account, resource
    resource = parts[5] if len(parts) == 6 else parts[-1]
    # S3 resources have no resource-type prefix; keep the bucket/key tail.
    return resource


def _as_list(x):
    """Normalize an IAM Action/Resource that may be a str, list, or absent."""
    if x is None:
        return []
    return x if isinstance(x, list) else [x]


def extract_sg_flows(resources):  # NOSONAR S3776 (#526): inherent complexity in tested tooling; refactoring solely for the metric risks behavior change without benefit
    """Map (src_sg_id, dst_sg_id) -> {port, protocol} from SG rules.

    Covers both inline aws_security_group ingress/egress and standalone
    aws_security_group_rule resources. Self-referential rules are skipped.
    """
    flows = {}

    def _port_label(frm, to):
        return str(frm) if frm == to else f"{frm}-{to}"

    for r in resources:
        if r.type == "aws_security_group":
            sg_id = r.values.get("id")
            for direction in ("ingress", "egress"):
                for rule in r.values.get(direction, []) or []:
                    if not isinstance(rule, dict):
                        continue
                    proto = rule.get("protocol", "tcp")
                    port = _port_label(rule.get("from_port", "?"),
                                       rule.get("to_port", "?"))
                    for peer in rule.get("security_groups", []) or []:
                        if peer == sg_id:
                            continue
                        src, dst = (peer, sg_id) if direction == "ingress" else (sg_id, peer)
                        flows[(src, dst)] = {"port": port, "protocol": proto}
        elif r.type == "aws_security_group_rule":
            src = r.values.get("source_security_group_id")
            dst = r.values.get("security_group_id")
            if src and dst and src != dst:
                flows[(src, dst)] = {
                    "port": _port_label(r.values.get("from_port", "?"),
                                        r.values.get("to_port", "?")),
                    "protocol": r.values.get("protocol", "tcp"),
                }
    return flows


def _tls_from_ssl_policy(policy):
    """Translate an ALB ssl_policy into a short TLS label, or None."""
    if not policy:
        return None
    if "TLS13" in policy or "TLS-1-2" in policy or "TLS13-1-2" in policy:
        return "TLS1.2+"
    return "TLS"


def extract_listener_map(resources):
    """Map an ALB's node id -> {port, protocol, tls} for the forward listener.

    The :80 redirect listener is annotation only; only a `forward` listener
    represents real downstream traffic, so it wins when present.
    """
    lb_by_arn = {r.values.get("arn"): r
                 for r in resources if r.type == "aws_lb" and r.values.get("arn")}
    out = {}
    for lis in resources:
        if lis.type != "aws_lb_listener":
            continue
        v = lis.values
        lb = lb_by_arn.get(v.get("load_balancer_arn"))
        if not lb:
            continue
        actions = v.get("default_action", []) or []
        atypes = {a.get("type") for a in actions if isinstance(a, dict)}
        is_forward = "forward" in atypes
        key = make_node_id(lb)
        meta = {
            "port": v.get("port"),
            "protocol": v.get("protocol"),
            "tls": _tls_from_ssl_policy(v.get("ssl_policy")),
            "is_forward": is_forward,
        }
        # Prefer a forward listener; otherwise keep whatever we have so the
        # edge-facing (Internet -> ALB) label still renders.
        if key not in out or (is_forward and not out[key].get("is_forward")):
            out[key] = meta
    return out


def extract_datastore_tls(resources):  # NOSONAR S3776 (#526): inherent complexity in tested tooling; refactoring solely for the metric risks behavior change without benefit
    """Map a data-store node id -> 'TLS' when transit encryption is enforced.

    RDS: an aws_db_parameter_group with rds.force_ssl=1 attached to the
    instance. ElastiCache: transit_encryption_enabled=true (rediss://).
    """
    forced_pgs = set()
    for pg in resources:
        if pg.type != "aws_db_parameter_group":
            continue
        for p in pg.values.get("parameter", []) or []:
            if (isinstance(p, dict) and p.get("name") == "rds.force_ssl"
                    and str(p.get("value")) == "1"):
                forced_pgs.add(pg.values.get("name"))
                break

    tls = {}
    for r in resources:
        if ((r.type == "aws_db_instance"
                and r.values.get("parameter_group_name") in forced_pgs)
                or (r.type == "aws_elasticache_replication_group"
                    and r.values.get("transit_encryption_enabled") is True)):
            tls[make_node_id(r)] = "TLS"
    return tls


def extract_task_containers(resources):  # NOSONAR S3776 (#526): inherent complexity in tested tooling; refactoring solely for the metric risks behavior change without benefit
    """Parse aws_ecs_task_definition container_definitions into C4 containers.

    Returns a list of {name, image, ports:[int,...]} dicts in definition order.
    Returns [] when no task definition parses (EC2/Azure/partial state) so the
    data-plane diagram falls back to a single ECS Service node.
    """
    containers = []
    for r in resources:
        if r.type != "aws_ecs_task_definition":
            continue
        raw = r.values.get("container_definitions")
        if isinstance(raw, str):
            try:
                defs = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                continue
        elif isinstance(raw, list):
            defs = raw
        else:
            continue
        for cd in defs if isinstance(defs, list) else []:
            if not isinstance(cd, dict):
                continue
            ports = []
            for pm in cd.get("portMappings", []) or []:
                if isinstance(pm, dict) and pm.get("containerPort") is not None:
                    ports.append(pm["containerPort"])
            containers.append({
                "name": cd.get("name", "container"),
                "image": cd.get("image", ""),
                "ports": ports,
            })
    return containers


def extract_iam_statements(resources):  # NOSONAR S3776 (#526): inherent complexity in tested tooling; refactoring solely for the metric risks behavior change without benefit
    """Flatten Allow statements from inline IAM policies.

    Returns a list of {owner, actions, resources (templated), raw_resources}.
    Handles str-or-list Action/Resource, single-dict Statement, and skips
    Deny / NotAction statements (cannot be summarized as a grant).
    """
    out = []
    for r in resources:
        if r.type not in ("aws_iam_role_policy", "aws_iam_policy"):
            continue
        doc = r.values.get("policy")
        if isinstance(doc, str):
            try:
                doc = json.loads(doc)
            except (json.JSONDecodeError, TypeError):
                continue
        if not isinstance(doc, dict):
            continue
        stmts = doc.get("Statement", [])
        if isinstance(stmts, dict):
            stmts = [stmts]
        for st in stmts if isinstance(stmts, list) else []:
            if not isinstance(st, dict) or st.get("Effect") != "Allow":
                continue
            if "Action" not in st:  # NotAction — not a summarizable grant
                continue
            raw_res = _as_list(st.get("Resource"))
            out.append({
                "owner": r.name,
                "actions": _as_list(st.get("Action")),
                "resources": [template_arn(a) for a in raw_res],
                "raw_resources": raw_res,
            })
    return out


def _arn_glob_match(pattern, arn):
    """Match an IAM resource pattern (with * and ?) against a concrete ARN."""
    if not isinstance(pattern, str) or not isinstance(arn, str):
        return False
    if pattern == "*":
        return True
    rx = "^" + re.escape(pattern).replace(r"\*", ".*").replace(r"\?", ".") + "$"
    return re.match(rx, arn) is not None


def _shorten_actions(actions):
    """Compact an action list to a single readable token.

    secretsmanager:GetSecretValue            -> GetSecretValue
    [GetSecretValue, DescribeSecret, ...]    -> GetSecretValue +2
    """
    if not actions:
        return None
    first = actions[0].split(":", 1)[-1]
    extra = len(actions) - 1
    return f"{first} +{extra}" if extra > 0 else first


# Map a data-store resource type to the IAM service prefix that acts on it, so
# a broad `Resource: "*"` grant for an unrelated service (e.g. xray, logs) does
# not get mis-attributed to the store.
_TARGET_SERVICE = {
    "aws_secretsmanager_secret": "secretsmanager",
    "aws_s3_bucket": "s3",
    "aws_ecr_repository": "ecr",
    "aws_kms_key": "kms",
    # C4 background view (#759). Existing callers pass only secrets, S3 and ECR,
    # so these cannot change the data-access or boundary outputs.
    "aws_sqs_queue": "sqs",
    "aws_glue_catalog_database": "glue",
    "aws_athena_workgroup": "athena",
    "aws_sns_topic": "sns",
}


def iam_summary_for(target_resource, statements):  # NOSONAR S3776 (#526): inherent complexity in tested tooling; refactoring solely for the metric risks behavior change without benefit
    """Find the IAM grant a component holds over target_resource.

    Returns (short_action, templated_arn, abbreviated_arn). Among all Allow
    statements whose Resource pattern matches the target's ARN, prefer those
    whose actions belong to the target's own service (a `Resource: "*"` xray or
    logs grant matches every ARN but is not a grant *over this store*), then
    prefer the most specific ARN pattern. Returns (None, None, None) when no
    service-relevant grant is found.
    """
    target_arn = target_resource.values.get("arn") if target_resource else None
    if not target_arn:
        return None, None, None
    svc = _TARGET_SERVICE.get(target_resource.type)

    best = None  # (relevant, specificity, actions, tmpl, pat)
    for st in statements:
        for pat, tmpl in zip(st["raw_resources"], st["resources"]):
            if not _arn_glob_match(pat, target_arn):
                continue
            relevant_actions = [a for a in st["actions"]
                                if svc and a.split(":", 1)[0] == svc]
            relevant = bool(relevant_actions)
            if pat == "*":
                specificity = 0
            elif "*" in pat:
                specificity = 1
            else:
                specificity = 2
            actions = relevant_actions if relevant else st["actions"]
            cand = (relevant, specificity, actions, tmpl, pat)
            if best is None or (cand[0], cand[1]) > (best[0], best[1]):
                best = cand

    # Only assert a grant we can attribute to the target's own service.
    if best is None or (svc and not best[0]):
        return None, None, None
    _relevant, _spec, actions, tmpl, pat = best
    table_arn = tmpl if pat != "*" else template_arn(target_arn)
    return _shorten_actions(actions), table_arn, abbreviate_arn(target_arn)


def collapse_group(resources, noun, threshold=3):
    """Render a category as individual nodes, or one summary node if numerous.

    Returns a list of (node_id, label) tuples. When the count exceeds the
    threshold the group collapses to a single 'Noun (N nouns)' node keyed by a
    stable synthetic id, keeping each diagram bite legible.
    """
    if not resources:
        return []
    if len(resources) > threshold:
        nid = "grp_" + "".join(c if c.isalnum() else "_" for c in noun.lower())
        return [(nid, f"{noun} ({len(resources)})")]
    return [(make_node_id(r), make_label(r)) for r in resources]


def _edge_label(*, protocol=None, port=None, tls=None, action=None,
                arn_abbrev=None, fallback=""):
    """Compose an enriched Mermaid edge label, falling back when data is absent.

    Examples: 'HTTPS:443 TLS1.2+', ':8080', 'PostgreSQL:5432 TLS',
    'GetSecretValue<br/>secret:example-*'.
    """
    parts = []
    if protocol and port:
        parts.append(f"{protocol}:{port}")
    elif port:
        parts.append(f":{port}")
    if tls:
        parts.append(tls)
    base = " ".join(parts)
    if action:
        base = f"{action} {base}".strip() if base else action
        if arn_abbrev:
            base += f"<br/>{arn_abbrev}"
    return base or fallback


# ---------------------------------------------------------------------------
# Module dependency detection
# ---------------------------------------------------------------------------


def detect_module_dependencies(resources):
    """Detect dependencies between Terraform modules.

    Returns a list of (src_module, dst_module) tuples where src depends on dst.
    """
    # Build module → set of all IDs/ARNs produced
    module_outputs = defaultdict(set)  # module → set of id/arn values
    id_to_module = {}  # id/arn value → module name

    for r in resources:
        mod = r.module
        for key in ("id", "arn"):
            val = r.values.get(key)
            if val and isinstance(val, str):
                module_outputs[mod].add(val)
                id_to_module[val] = mod

    # Scan each resource's values for references to other modules' outputs
    deps = set()
    for r in resources:
        _find_module_refs(r.module, r.values, id_to_module, deps)

    return sorted(deps)


def _find_module_refs(source_module, values, id_to_module, deps):
    """Recursively scan values for references to other modules."""
    if isinstance(values, str):
        target_mod = id_to_module.get(values)
        if target_mod and target_mod != source_module:
            deps.add((source_module, target_mod))
    elif isinstance(values, dict):
        for k, v in values.items():
            if k in ("id", "arn", "tags", "tags_all"):
                continue
            _find_module_refs(source_module, v, id_to_module, deps)
    elif isinstance(values, list):
        for item in values:
            _find_module_refs(source_module, item, id_to_module, deps)


# ---------------------------------------------------------------------------
# Subnet / VPC grouping helpers
# ---------------------------------------------------------------------------


def get_vpc_info(resources):
    """Extract VPC CIDR from resources."""
    for r in resources:
        if r.type in ("aws_vpc", "azurerm_virtual_network"):
            cidr = r.values.get("cidr_block", "")
            if not cidr:
                addr_space = r.values.get("address_space", [])
                cidr = addr_space[0] if addr_space else ""
            return cidr
    return ""


def classify_subnets(resources):
    """Classify subnets as public or private based on tags/name."""
    public = []
    private = []
    for r in resources:
        if r.type not in ("aws_subnet", "azurerm_subnet"):
            continue
        tags = r.values.get("tags", {}) or {}
        name = tags.get("Name", r.values.get("name", r.name)).lower()
        cidr = r.values.get("cidr_block", r.values.get("address_prefixes", [""])[0] if isinstance(r.values.get("address_prefixes"), list) else "")
        if "public" in name:
            public.append(cidr)
        else:
            private.append(cidr)
    return public, private


# ---------------------------------------------------------------------------
# Diagram generators
# ---------------------------------------------------------------------------


def _esc(text):
    """Escape text for Mermaid labels."""
    return text.replace('"', "'").replace("\n", " ")


def _region_for(resources):
    """Best-effort region label for the cloud subgraph header."""
    for r in resources:
        if r.type == "aws_vpc":
            return "us-east-1"
        if r.type == "azurerm_virtual_network":
            return r.values.get("location", "")
    return ""


def _pick_containers(containers):  # NOSONAR S3776 (#526): inherent complexity in tested tooling; refactoring solely for the metric risks behavior change without benefit
    """Classify parsed task containers into (proxy, app, heimdall) roles."""
    proxy = app = heimdall = None
    nodes = {}
    for c in containers:
        cid = "task_" + "".join(ch if ch.isalnum() else "_" for ch in c["name"])
        nodes[cid] = c
        low = c["name"].lower()
        if "nginx" in low or 8080 in c["ports"]:
            proxy = proxy or (cid, c)
        elif "heimdall" in low:
            heimdall = heimdall or (cid, c)
        else:
            app = app or (cid, c)
    if proxy is None and nodes:
        first_id = next(iter(nodes))
        proxy = (first_id, nodes[first_id])
    if app is None:
        for cid, c in nodes.items():
            if not (proxy and cid == proxy[0]):
                app = (cid, c)
                break
    return proxy, app, heimdall, nodes


# ---------------------------------------------------------------------------
# Native C4 (#759)
#
# The L1 and L2 views are emitted as Mermaid's native C4 types (C4Context,
# C4Container) instead of hand-rolled `graph` blocks, so every element is a real
# C4 element type and every Rel carries its technology as a first-class argument.
#
# Two properties of Mermaid's C4 renderer shape this code (measured in #759
# Phase 0): it draws NO legend, so each view is followed by a legend table; and
# it has NO collision avoidance, placing elements on a grid in declaration order.
# So elements are declared tier by tier (people, edge, application, data), and
# the container level is split into focused views that stay small enough to lay
# out cleanly, rather than one view of everything.
# ---------------------------------------------------------------------------

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_ACCOUNT_ID_RE = re.compile(r"(?<!\d)\d{12}(?!\d)")



def c4_text(value):
    """Make any value safe as a quoted C4 macro argument.

    Strips ANSI escape sequences and C0/C1 control characters (a captured
    `terraform` output can carry SGR codes), collapses whitespace, replaces the
    double quote that would end the argument, and scrubs 12-digit account ids,
    which appear in some generated resource names. The placeholder is
    `[account]`, not `<account>`: Mermaid treats `<...>` as markup and drops it.
    """
    text = _ANSI_RE.sub("", str(value if value is not None else ""))
    text = _CTRL_RE.sub(" ", text)
    text = text.replace('"', "'")
    text = _ACCOUNT_ID_RE.sub("[account]", text)
    return " ".join(text.split())


def c4_id(value):
    """A C4 alias: letters, digits and underscores, never starting with a digit."""
    alias = "".join(ch if ch.isalnum() else "_" for ch in str(value))
    return alias if alias[:1].isalpha() else f"e_{alias}"


# Legend rows per element kind, in the order they should appear.
_C4_LEGEND = [
    ("Person", "Person", "A human user of the system"),
    ("System", "Software system", "The system in scope"),
    ("System_Ext", "External system", "Outside this boundary; not deployed by this repository"),
    ("Container", "Container", "A separately running unit: a task container or a function"),
    ("ContainerDb", "Container (data)", "A data store"),
    ("Component", "Component", "A unit inside one container: here, a function or a configuration block"),
    ("SystemDb", "Software system (data)", "A shared data store at system scope"),
    ("Deployment_Node", "Deployment node", "Infrastructure a container runs on: region, network, cluster, host group"),
    ("Boundary", "Boundary", "Dashed outline grouping what is inside it"),
    ("Rel", "Relationship", "Arrow labelled intent [technology]"),
]


class C4View:
    """Accumulates one native C4 diagram and renders it with a legend."""

    def __init__(self, kind, title, heading):
        self.kind = kind
        self.title = title
        self.heading = heading
        self.body = []
        self.used = set()
        self.aliases = set()
        self.rels = 0
        self._depth = 1

    def _add(self, line):
        self.body.append("  " * self._depth + line)

    def element(self, macro, alias, label, technology=None, description=None):
        """Declare Person/System/System_Ext/Container/ContainerDb once per alias."""
        if alias in self.aliases:
            return alias
        self.aliases.add(alias)
        self.used.add(macro)
        args = [alias, f'"{c4_text(label)}"']
        if macro in ("Container", "ContainerDb", "Component"):
            args.append(f'"{c4_text(technology or "")}"')
            if description:
                args.append(f'"{c4_text(description)}"')
        elif description or technology:
            args.append(f'"{c4_text(description or technology)}"')
        self._add(f"{macro}({', '.join(args)})")
        return alias

    def open_boundary(self, macro, alias, label):
        self.used.add("Boundary")
        self._add(f'{macro}({alias}, "{c4_text(label)}") {{')
        self._depth += 1

    def open_node(self, alias, label, technology):
        """A C4 Deployment_Node: infrastructure that containers run on."""
        self.used.add("Deployment_Node")
        self._add(f'Deployment_Node({alias}, "{c4_text(label)}", "{c4_text(technology)}") {{')
        self._depth += 1

    def close_boundary(self):
        self._depth -= 1
        self._add("}")

    def rel(self, src, dst, label, technology):
        if src not in self.aliases or dst not in self.aliases:
            return
        self.used.add("Rel")
        self.rels += 1
        self._add(f'Rel({src}, {dst}, "{c4_text(label)}", "{c4_text(technology)}")')

    def render(self, shapes_in_row=3):
        if not self.aliases:
            return ""
        lines = [f"## {self.heading}", "", _MERMAID_FENCE, self.kind,
                 f"  title {c4_text(self.title)}"]
        lines += self.body
        lines.append(f'  UpdateLayoutConfig($c4ShapeInRow="{shapes_in_row}", $c4BoundaryInRow="1")')
        lines.append("```")
        lines.append("")
        lines.append("| Element | C4 type | Meaning |")
        lines.append("|---|---|---|")
        for macro, name, meaning in _C4_LEGEND:
            if macro in self.used:
                lines.append(f"| `{macro}` | {name} | {meaning} |")
        return "\n".join(lines)


def _short(text, limit=60):
    """First clause of a description, bounded, so boxes stay readable."""
    text = c4_text(text)
    for sep in (" — ", " - ", ". ", "; ", " ("):
        if sep in text:
            text = text.split(sep, 1)[0]
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _role_name(arn_or_name):
    return str(arn_or_name or "").rsplit("/", 1)[-1]


def role_statements(resources):
    """Map IAM role name -> its inline-policy Allow statements.

    Reuses extract_iam_statements one policy at a time rather than changing its
    output, which the boundary JSON consumes.
    """
    out = defaultdict(list)
    for r in resources:
        if r.type == "aws_iam_role_policy" and r.mode == "managed":
            out[_role_name(r.values.get("role"))].extend(extract_iam_statements([r]))
    return dict(out)


def _grant(target, statements):
    """Short action summary a role holds over target, or None."""
    if target.type not in _TARGET_SERVICE:
        return None
    return iam_summary_for(target, statements)[0]


def _store_label(r):
    v = r.values
    return (v.get("bucket") or v.get("name") or v.get("identifier")
            or v.get("replication_group_id") or r.name)


def _store_technology(r):
    v = r.values
    if r.type == "aws_db_instance":
        return f"RDS {v.get('engine', '')} {v.get('engine_version', '')}".strip()
    if r.type == "aws_rds_cluster":
        return f"Aurora {v.get('engine', '')}".strip()
    if r.type == "aws_elasticache_replication_group":
        return f"ElastiCache {v.get('engine', 'redis')} {v.get('engine_version', '')}".strip()
    if r.type == "aws_s3_bucket":
        return "S3"
    if r.type == "aws_sqs_queue":
        return "SQS"
    if r.type == "aws_secretsmanager_secret":
        return "Secrets Manager"
    if r.type == "aws_glue_catalog_database":
        return "Glue Data Catalog"
    if r.type == "aws_athena_workgroup":
        return "Athena"
    if r.type == "aws_sns_topic":
        return "SNS"
    return make_label(r)


def _managed(resources, *types):
    return [r for r in resources if r.type in types and r.mode == "managed"]


def generate_c4_context(resources, pattern):
    """C4 Level 1 (C4Context), derived from state rather than hardcoded."""
    pattern_label = PATTERN_NAMES.get(pattern, pattern.upper())
    region = _region_for(resources)
    view = C4View("C4Context", f"System Context: SPARC ({pattern_label})",
                  "System Context (C4 Level 1)")

    alb = next(iter(_managed(resources, "aws_lb", "azurerm_application_gateway")), None)
    roles = _managed(resources, "aws_iam_role")
    oidc = any("token.actions.githubusercontent.com" in str(r.values.get("assume_role_policy", ""))
               for r in roles)
    emit_repos = sorted({r.values.get("tags", {}).get("Repository") for r in roles
                         if r.values.get("tags", {}).get("Purpose") == "profile-evidence-emit"} - {None})
    scan_repos = sorted({r.values.get("tags", {}).get("Repository") for r in roles
                         if r.values.get("tags", {}).get("Purpose") == "profile-compliance-scan"} - {None})
    ses_domains = _managed(resources, "aws_ses_domain_identity")
    ses_inbound = _managed(resources, "aws_ses_receipt_rule")
    secrets = _managed(resources, "aws_secretsmanager_secret")
    idp = any("oidc" in str(s.values.get("name", "")).lower() for s in secrets)
    github_oauth = any("github" in str(s.values.get("name", "")).lower() for s in secrets)

    # Tier 1: people
    if alb:
        view.element("Person", "user", "SPARC User", description="Assessor or system owner, via browser")
    if oidc:
        view.element("Person", "operator", "Operator", description="Changes infrastructure through CI/CD")
    # Tier 2: the system
    cloud = "AWS" if pattern != "azure-vm" else "Azure"
    view.open_boundary("Enterprise_Boundary", "cloud", f"{cloud} account{f' ({region})' if region else ''}")
    view.element("System", "sparc", "SPARC Platform", description=f"Compliance evidence and OSCAL authoring on {pattern_label}")
    view.close_boundary()
    # Tier 3: external systems
    if idp:
        view.element("System_Ext", "idp", "OIDC Identity Provider", description="User sign-in and MFA")
    if github_oauth:
        view.element("System_Ext", "gh_oauth", "GitHub OAuth", description="Alternative user sign-in")
    if oidc:
        view.element("System_Ext", "gha", "GitHub Actions", description="CI/CD, federated through OIDC")
    if ses_domains or ses_inbound:
        view.element("System_Ext", "mail", "Email", description="Outbound notices and inbound mail via SES")
    if emit_repos:
        view.element("System_Ext", "producers", f"Evidence producers ({len(emit_repos)} repositories)",
                     description="Emit HDF evidence, one write-only role each")
    if scan_repos:
        view.element("System_Ext", "profiles", f"Profile repositories ({len(scan_repos)})",
                     description="Self-test scans, one read-only role each")

    # Relationships
    listener = extract_listener_map(resources).get(make_node_id(alb), {}) if alb else {}
    web = _edge_label(protocol=listener.get("protocol"), port=listener.get("port"),
                      tls=listener.get("tls"), fallback="HTTPS")
    view.rel("user", "sparc", "Uses", web)
    view.rel("user", "idp", "Signs in with", "OIDC")
    view.rel("idp", "sparc", "Issues identity token", "OIDC ID token")
    view.rel("user", "gh_oauth", "Signs in with", "OAuth 2.0")
    view.rel("operator", "gha", "Merges changes", "Git")
    view.rel("gha", "sparc", "Plans and applies", "OIDC to STS, Terraform")
    if ses_domains:
        view.rel("sparc", "mail", "Sends notices", "SES SMTP, STARTTLS")
    if ses_inbound:
        view.rel("mail", "sparc", "Delivers inbound mail", "SES receipt rule")
    view.rel("producers", "sparc", "Write evidence", "OIDC to STS, S3 PutObject, SSE-KMS")
    view.rel("profiles", "sparc", "Scan (read-only)", "OIDC to STS, AWS read APIs")
    return view.render(shapes_in_row=3)


def _container_definition(resources, name):
    """The raw container definition named `name`, from any task definition."""
    for r in _managed(resources, "aws_ecs_task_definition"):
        raw = r.values.get("container_definitions")
        try:
            defs = json.loads(raw) if isinstance(raw, str) else (raw or [])
        except (json.JSONDecodeError, TypeError):
            continue
        for cd in defs if isinstance(defs, list) else []:
            if isinstance(cd, dict) and cd.get("name") == name:
                return cd
    return None


def _heimdall_route(resources, proxy_name):
    """None if the proxy does not enable its Heimdall server block; else the host ('' if unknown)."""
    cd = _container_definition(resources, proxy_name) or {}
    command = " ".join(str(x) for x in (cd.get("command") or []) + (cd.get("entryPoint") or []))
    if not re.search(r"heimdall\.conf(?!\.disabled)", command):
        return None
    env = {e.get("name"): e.get("value") for e in cd.get("environment") or [] if isinstance(e, dict)}
    return env.get("NGINX_HOST") or ""


def generate_c4_containers_request(resources, pattern, listener_map, containers,
                                   datastore_tls, role_stmts):
    """C4 Level 2, request path: user -> edge -> task containers -> data."""
    pattern_label = PATTERN_NAMES.get(pattern, pattern.upper())
    view = C4View("C4Container", f"Containers, request path: SPARC ({pattern_label})",
                  "Containers: request path (C4 Level 2)")

    alb = next(iter(_managed(resources, "aws_lb", "azurerm_application_gateway")), None)
    waf = next(iter(_managed(resources, "aws_wafv2_web_acl")), None)
    rds = next(iter(_managed(resources, "aws_db_instance", "aws_rds_cluster",
                             "azurerm_postgresql_flexible_server")), None)
    redis = next(iter(_managed(resources, "aws_elasticache_replication_group",
                               "azurerm_redis_cache")), None)
    task = next(iter(_managed(resources, "aws_ecs_task_definition")), None)
    task_role = _role_name(task.values.get("task_role_arn")) if task else ""
    stmts = role_stmts.get(task_role, [])
    buckets = [b for b in _managed(resources, "aws_s3_bucket") if _grant(b, stmts)]
    secrets = [s for s in _managed(resources, "aws_secretsmanager_secret") if _grant(s, stmts)]

    view.element("Person", "user", "SPARC User")
    view.open_boundary("System_Boundary", "sparc", "SPARC Platform")
    # Tier: edge
    if alb:
        tech = "AWS ALB" + (" + WAFv2" if waf else "")
        lm = listener_map.get(make_node_id(alb), {})
        view.element("Container", "alb", "Application Load Balancer", tech,
                     f"TLS termination{', WAF' if waf else ''}"
                     + (f", {lm.get('tls')}" if lm.get("tls") else ""))
    # Tier: application
    proxy = app = heimdall = None
    if containers:
        proxy, app, heimdall, nodes = _pick_containers(containers)
        view.open_boundary("Container_Boundary", "task",
                           f"ECS task: {task.values.get('family', 'service')}" if task else "ECS task")
        # Declare in request order (proxy, app, then the rest) so the grid layout
        # puts the ALB's target nearest the ALB.
        first = [x[0] for x in (proxy, app, heimdall) if x]
        ordered = first + [cid for cid in nodes if cid not in first]
        for cid in ordered:
            c = nodes[cid]
            image = str(c.get("image", "")).split("/")[-1].split("@")[0]
            ports = ", ".join(f":{p}" for p in c["ports"])
            view.element("Container", cid, c["name"], image or "container", ports)
        view.close_boundary()
    # Tier: data
    for store in (rds, redis):
        if store:
            view.element("ContainerDb", make_node_id(store), _store_label(store), _store_technology(store))
    for b in buckets:
        view.element("ContainerDb", make_node_id(b), _store_label(b), "S3")
    if secrets:
        label = _store_label(secrets[0]) if len(secrets) == 1 else f"Secrets ({len(secrets)})"
        view.element("ContainerDb", "secrets", label, "Secrets Manager")
    view.close_boundary()

    # Relationships (the existing port/protocol enrichment, as Rel technology)
    lm = listener_map.get(make_node_id(alb), {}) if alb else {}
    view.rel("user", "alb", "Uses", _edge_label(protocol=lm.get("protocol"), port=lm.get("port"),
                                                tls=lm.get("tls"), fallback="HTTPS"))
    if proxy:
        pport = proxy[1]["ports"][0] if proxy[1]["ports"] else None
        view.rel("alb", proxy[0], "Forwards to", _edge_label(protocol="HTTP", port=pport, fallback="HTTP"))
    if proxy and app and app[0] != proxy[0]:
        aport = app[1]["ports"][0] if app[1]["ports"] else None
        view.rel(proxy[0], app[0], "Proxies to", _edge_label(protocol="HTTP", port=aport, fallback="HTTP") + " localhost")
    # The shipped nginx image carries the Heimdall server block disabled; the task
    # definition's command enables it (envsubst of NGINX_HOST). Draw the route only
    # when that command is present, and name the host it matches.
    route = _heimdall_route(resources, proxy[1]["name"]) if proxy and heimdall else None
    if route is not None:
        hport = heimdall[1]["ports"][0] if heimdall[1]["ports"] else None
        host = f", Host: {route}" if route else ""
        view.rel(proxy[0], heimdall[0], "Proxies to",
                 _edge_label(protocol="HTTP", port=hport, fallback="HTTP") + f" localhost{host}")
    # Only the app container's database edge is drawn: that is what the task
    # definition shows. Nothing in state says which other container connects.
    if app and rds:
        view.rel(app[0], make_node_id(rds), "Reads and writes",
                 _edge_label(protocol="PostgreSQL", port=5432, tls=datastore_tls.get(make_node_id(rds)),
                             fallback="PostgreSQL:5432"))
    if app and redis:
        view.rel(app[0], make_node_id(redis), "Caches in",
                 _edge_label(protocol="Redis", port=6379, tls=datastore_tls.get(make_node_id(redis)),
                             fallback="Redis:6379"))
    if app:
        for b in buckets:
            view.rel(app[0], make_node_id(b), "Uses", f"S3 API: {_grant(b, stmts)}")
        if secrets:
            view.rel(app[0], "secrets", "Uses", f"Secrets Manager API: {_grant(secrets[0], stmts)}")
    return view.render(shapes_in_row=3)


def _lambda_triggers(resources):
    """function name -> list of (trigger label, technology)."""
    out = defaultdict(list)
    fn_by_arn = {r.values.get("arn"): r.values.get("function_name")
                 for r in _managed(resources, "aws_lambda_function")}
    rules = {r.values.get("name"): r for r in _managed(resources, "aws_cloudwatch_event_rule")}
    for t in _managed(resources, "aws_cloudwatch_event_target"):
        fn = fn_by_arn.get(t.values.get("arn"))
        rule = rules.get(t.values.get("rule"))
        if fn and rule:
            out[fn].append(("EventBridge rule", rule.values.get("schedule_expression") or "event pattern"))
    for s in _managed(resources, "aws_scheduler_schedule"):
        for tgt in s.values.get("target") or []:
            fn = fn_by_arn.get(tgt.get("arn"))
            if fn:
                out[fn].append(("EventBridge Scheduler", s.values.get("schedule_expression", "")))
    for rule in _managed(resources, "aws_ses_receipt_rule"):
        for action in rule.values.get("lambda_action") or []:
            fn = fn_by_arn.get(action.get("function_arn"))
            if fn:
                out[fn].append(("SES receipt rule", "inbound mail"))
    for rot in _managed(resources, "aws_secretsmanager_secret_rotation"):
        fn = fn_by_arn.get(rot.values.get("rotation_lambda_arn"))
        if fn:
            out[fn].append(("Secrets Manager rotation", "rotation schedule"))
    return dict(out)


def generate_c4_containers_background(resources, pattern, role_stmts):
    """C4 Level 2, background work: functions, their triggers and their stores."""
    pattern_label = PATTERN_NAMES.get(pattern, pattern.upper())
    functions = _managed(resources, "aws_lambda_function")
    if not functions:
        return ""
    view = C4View("C4Container", f"Containers, background jobs and analytics: SPARC ({pattern_label})",
                  "Containers: background jobs and analytics (C4 Level 2)")
    targets = _managed(resources, "aws_s3_bucket", "aws_secretsmanager_secret", "aws_sqs_queue",
                       "aws_glue_catalog_database", "aws_athena_workgroup", "aws_sns_topic")
    triggers = _lambda_triggers(resources)
    kinds = sorted({label for items in triggers.values() for label, _ in items})

    # Tier: triggers, as external systems (AWS-managed services, not ours to decompose)
    for kind in kinds:
        view.element("System_Ext", c4_id(kind), kind, description="AWS-managed trigger")
    view.open_boundary("System_Boundary", "sparc", "SPARC Platform")
    # Mermaid's C4 renderer has no collision avoidance and lays shapes out in
    # declaration order, two per row. So each function is declared next to the
    # stores only it uses, keeping those edges short; stores several functions
    # share come last.
    edges = []
    for fn in functions:
        stmts = role_stmts.get(_role_name(fn.values.get("role")), [])
        for t in targets:
            action = _grant(t, stmts)
            if action:
                edges.append((make_node_id(fn), t, action))
    users = defaultdict(set)
    for fid, t, _a in edges:
        users[make_node_id(t)].add(fid)
    for fn in functions:
        fid = make_node_id(fn)
        view.element("Container", fid, fn.values.get("function_name", fn.name),
                     f"Lambda, {fn.values.get('runtime', '')}".strip(", "),
                     _short(fn.values.get("description")) or None)
        for f2, t, _a in edges:
            if f2 == fid and users[make_node_id(t)] == {fid}:
                view.element("ContainerDb", make_node_id(t), _store_label(t), _store_technology(t))
    for _fid, t, _a in edges:
        view.element("ContainerDb", make_node_id(t), _store_label(t), _store_technology(t))
    view.close_boundary()

    for fn in functions:
        name = fn.values.get("function_name", fn.name)
        for label, tech in triggers.get(name, []):
            view.rel(c4_id(label), make_node_id(fn), "Invokes", tech)
    for fid, t, action in edges:
        view.rel(fid, make_node_id(t), "Uses", f"{_store_technology(t)} API: {action}")
    return view.render(shapes_in_row=2)


_PORT_TECH = {"5432": "PostgreSQL", "6379": "Redis", "443": "HTTPS", "80": "HTTP",
              "8080": "HTTP", "3000": "HTTP", "3001": "HTTP", "22": "SSH"}


def _region_from_arns(resources):
    """The region the state lives in, read from any regional ARN."""
    for r in resources:
        parts = str(r.values.get("arn", "")).split(":")
        if len(parts) > 3 and parts[3]:
            return parts[3]
    return _region_for(resources)


def generate_c4_deployment(resources, pattern, containers):
    """C4 Deployment: containers placed on region, VPC, subnets, cluster, host groups.

    Relationships come from security-group flows, so an arrow means the network
    actually permits that connection, not that one is assumed.
    """
    vpc = next(iter(_managed(resources, "aws_vpc")), None)
    if not vpc:
        return ""
    pattern_label = PATTERN_NAMES.get(pattern, pattern.upper())
    region = _region_from_arns(resources)
    view = C4View("C4Deployment", f"Deployment: SPARC ({pattern_label}, {region})",
                  "Deployment")

    public, private = classify_subnets(resources)
    alb = next(iter(_managed(resources, "aws_lb")), None)
    waf = next(iter(_managed(resources, "aws_wafv2_web_acl")), None)
    nats = _managed(resources, "aws_nat_gateway")
    service = next(iter(_managed(resources, "aws_ecs_service")), None)
    rds = next(iter(_managed(resources, "aws_db_instance", "aws_rds_cluster")), None)
    redis = next(iter(_managed(resources, "aws_elasticache_replication_group")), None)
    asgs = _managed(resources, "aws_autoscaling_group")
    templates = {t.values.get("id"): t for t in _managed(resources, "aws_launch_template")}
    instances = _managed(resources, "aws_instance")
    lambdas = _managed(resources, "aws_lambda_function")
    in_vpc = [f for f in lambdas if (f.values.get("vpc_config") or [{}])[0].get("subnet_ids")]
    regional = [f for f in lambdas if f not in in_vpc]
    buckets = _managed(resources, "aws_s3_bucket")

    sg_owner = {}  # security-group id -> element alias
    port_owner = {}  # task container port -> the container alias listening on it
    sg_names = {g.values.get("id"): g.values.get("name") for g in _managed(resources, "aws_security_group")}

    def own(sg_ids, alias):
        for sg in sg_ids or []:
            sg_owner.setdefault(sg, alias)

    view.open_node("region", region, "AWS Region")
    view.open_node("vpc", f"{vpc.values.get('tags', {}).get('Name') or 'VPC'}",
                   vpc.values.get("cidr_block", ""))
    # The edge tier is drawn whenever it exists. Subnets are classified by name,
    # so a public subnet without "public" in its name must not make the ALB
    # (and every edge into the task) disappear.
    if alb or nats:
        if public:
            view.open_node("public", f"Public subnets ({len(public)})", ", ".join(public))
        if alb:
            view.element("Container", "alb", "Application Load Balancer",
                         "AWS ALB" + (" + WAFv2" if waf else ""))
            own(alb.values.get("security_groups"), "alb")
        for i, _nat in enumerate(nats):
            view.element("Container", f"nat{i}", "NAT gateway", "AWS NAT gateway", "Private-subnet egress")
        if public:
            view.close_boundary()
    view.open_node("private", f"Private subnets ({len(private)})", ", ".join(private))
    task_target = None
    if service:
        sv = service.values
        view.open_node("ecs", f"ECS service {sv.get('name', '')}".strip(),
                       f"{sv.get('launch_type') or 'ECS'}, desired {sv.get('desired_count', '?')}")
        # The security group belongs to the task's network interface, not to any
        # one container, so outbound flows start at the ENI. Inbound flows are
        # resolved by port to the container that listens on it (below).
        sgs = [sg for nc in sv.get("network_configuration") or [] for sg in nc.get("security_groups") or []]
        view.element("Container", "d_task_eni", "Task network interface",
                     "awsvpc ENI", ", ".join(sg_names.get(sg, sg) for sg in sgs) or None)
        task_target = "d_task_eni"
        own(sgs, task_target)
        if containers:
            proxy, app, heimdall, nodes = _pick_containers(containers)
            first = [x[0] for x in (proxy, app, heimdall) if x]
            for cid in first + [c for c in nodes if c not in first]:
                c = nodes[cid]
                image = str(c.get("image", "")).split("/")[-1].split("@")[0]
                view.element("Container", f"d_{cid}", c["name"], image or "container",
                             ", ".join(f":{p}" for p in c["ports"]))
        if containers:
            for c in containers:
                cid = "task_" + "".join(ch if ch.isalnum() else "_" for ch in c["name"])
                for port in c["ports"]:
                    port_owner[str(port)] = f"d_{cid}"
        view.close_boundary()
    for asg in asgs:
        av = asg.values
        lt = templates.get(((av.get("launch_template") or [{}])[0]).get("id"))
        itype = lt.values.get("instance_type", "") if lt else ""
        alias = f"asg_{c4_id(av.get('name', asg.name))}"
        view.open_node(f"n_{alias}", f"ASG {av.get('name', asg.name)}",
                       f"{itype}, {av.get('min_size', '?')} to {av.get('max_size', '?')}".strip(", "))
        view.element("Container", alias, "Instance", f"EC2 {itype}".strip())
        view.close_boundary()
        if lt:
            own(lt.values.get("vpc_security_group_ids"), alias)
            for ni in lt.values.get("network_interfaces") or []:
                own(ni.get("security_groups"), alias)
    for inst in instances:
        iv = inst.values
        alias = f"ec2_{c4_id(inst.name)}"
        view.element("Container", alias, iv.get("tags", {}).get("Name") or inst.name,
                     f"EC2 {iv.get('instance_type', '')}".strip())
        own(iv.get("vpc_security_group_ids"), alias)
    for fn in in_vpc:
        alias = f"d_{make_node_id(fn)}"
        view.element("Container", alias, fn.values.get("function_name", fn.name),
                     f"Lambda, {fn.values.get('runtime', '')}".strip(", "), "VPC-attached")
        own((fn.values.get("vpc_config") or [{}])[0].get("security_group_ids"), alias)
    for store in (rds, redis):
        if store:
            sv = store.values
            detail = sv.get("instance_class") or sv.get("node_type") or ""
            az = "multi-AZ" if sv.get("multi_az") else "single-AZ"
            alias = f"d_{make_node_id(store)}"
            view.element("ContainerDb", alias, _store_label(store),
                         f"{_store_technology(store)}, {detail}, {az}".replace(", ,", ","))
            own(sv.get("vpc_security_group_ids") or sv.get("security_group_ids"), alias)
    view.close_boundary()  # private
    view.close_boundary()  # vpc
    if regional or buckets:
        view.open_node("managed", "Regional services, outside the VPC", "AWS-managed")
        for fn in regional:
            view.element("Container", f"d_{make_node_id(fn)}", fn.values.get("function_name", fn.name),
                         f"Lambda, {fn.values.get('runtime', '')}".strip(", "))
        for b in buckets:
            view.element("ContainerDb", f"d_{make_node_id(b)}", _store_label(b), "S3")
        view.close_boundary()
    view.close_boundary()  # region

    # Relationships from security-group flows. A rule pair in both directions
    # on one port is one connection: keep the direction whose destination is
    # the side that listens on that port (a data store, or the task).
    listens = {}
    for store in (rds, redis):
        if store:
            listens[f"d_{make_node_id(store)}"] = {str(store.values.get("port") or
                                                      (5432 if store.type != "aws_elasticache_replication_group" else 6379))}
    if task_target and containers:
        listens[task_target] = {str(p) for c in containers for p in c["ports"]}
    flows = extract_sg_flows(resources)
    seen = set()
    for (src_sg, dst_sg), meta in sorted(flows.items()):
        src, dst = sg_owner.get(src_sg), sg_owner.get(dst_sg)
        port = str(meta.get("port", ""))
        if not src or not dst or src == dst:
            continue
        if (dst, src, port) in seen:
            continue
        if port in listens.get(src, set()) and port not in listens.get(dst, set()):
            src, dst = dst, src
        seen.add((src, dst, port))
        if dst == task_target and port in port_owner:
            dst = port_owner[port]  # inbound to the task: the container listening on it
        tech = f"{_PORT_TECH.get(port, (meta.get('protocol') or 'TCP').upper())}:{port}"
        view.rel(src, dst, "Connects to", tech)
    return view.render(shapes_in_row=2)


def _oidc_repos(role):
    """Repositories a role's GitHub OIDC trust names (tag first, then the sub claim)."""
    tags = role.values.get("tags") or {}
    if tags.get("Repository"):
        return {tags["Repository"]}
    trust = str(role.values.get("assume_role_policy", ""))
    if "token.actions.githubusercontent.com" not in trust:
        return set()
    return set(re.findall(r"repo:[A-Za-z0-9._-]+?(?:@\d+|\*)?/([A-Za-z0-9._-]+?)(?:@\d+|\*)?:", trust))


# Generic fleet capabilities: a repository holding only these is drawn as part of
# the fleet rather than as a system of its own.
_FLEET_PURPOSES = {"profile-evidence-emit", "profile-compliance-scan"}


def generate_c4_landscape(resources):
    """System Landscape: every repository with an identity in this account.

    Mermaid has no landscape type, so this is a C4Context whose scope is the
    whole estate. A repository with its own bespoke identities is its own
    system; repositories holding only the generic fleet roles (emit, scan) are
    one fleet system, enumerated in the table underneath.
    """
    roles = _managed(resources, "aws_iam_role")
    caps = defaultdict(set)
    for role in roles:
        purpose = (role.values.get("tags") or {}).get("Purpose") or "unlabelled"
        for repo in _oidc_repos(role):
            caps[repo].add(purpose)
    if not caps:
        return ""
    evidence = next((b for b in _managed(resources, "aws_s3_bucket")
                     if any(f"arn:aws:s3:::{b.values.get('bucket')}/" in str(st.get("raw_resources"))
                            for rn, sts in role_statements(resources).items() if rn.endswith("-emit")
                            for st in sts)), None)

    fleet = sorted(r for r, p in caps.items() if p <= _FLEET_PURPOSES)
    systems = sorted(r for r in caps if r not in fleet)
    view = C4View("C4Context", "System Landscape: repositories with an identity in this account",
                  "System Landscape")
    view.open_boundary("Enterprise_Boundary", "estate", "Risk Sentinel estate")
    view.element("System", "sparc_platform", "SPARC Platform (this account)",
                 description="Runtime deployed by this repository")
    if evidence:
        view.element("SystemDb", "evidence", "Evidence store",
                     description=f"S3 {_store_label(evidence)}, canonical per-repository layout")
    for repo in systems:
        view.element("System", c4_id(f"repo_{repo}"), repo,
                     description=_short(", ".join(sorted(caps[repo])), 70))
    if fleet:
        view.element("System", "fleet", f"Evidence producer fleet ({len(fleet)} repositories)",
                     description="One write-only emit role each; aws:// profiles also a read-only scan role")
    view.close_boundary()

    for repo in systems:
        alias = c4_id(f"repo_{repo}")
        p = caps[repo]
        if evidence and any("emit" in x or "publish-evidence" in x for x in p):
            view.rel(alias, "evidence", "Writes evidence", "OIDC to STS, S3 PutObject")
        if any("read" in x for x in p):
            view.rel(alias, "evidence", "Reads evidence", "OIDC to STS, S3 GetObject")
        if any(x in ("ci-cd-trust",) for x in p):
            view.rel(alias, "sparc_platform", "Deploys", "OIDC to STS, Terraform")
        if any("scan" in x or "discovery" in x for x in p):
            view.rel(alias, "sparc_platform", "Scans", "OIDC to STS, AWS read APIs")
    if fleet and evidence:
        view.rel("fleet", "evidence", "Writes evidence", "OIDC to STS, S3 PutObject")
    if fleet and any("profile-compliance-scan" in caps[r] for r in fleet):
        view.rel("fleet", "sparc_platform", "Scans (read-only)", "OIDC to STS, AWS read APIs")

    out = view.render(shapes_in_row=2)
    rows = ["", "| Repository | Drawn as | Identities in this account (role Purpose) |", "|---|---|---|"]
    for repo in sorted(caps):
        rows.append(f"| `{repo}` | {'fleet' if repo in fleet else 'own system'} | "
                    f"{', '.join(sorted(caps[repo]))} |")
    return out + "\n" + "\n".join(rows)


# ---------------------------------------------------------------------------
# C4 Level 3: components (#759 Phase 4)
#
# Derived where this repository owns the source: each Lambda's handler module
# is parsed with `ast` (functions are components, calls between them are
# relationships, and boto3 clients and literal HTTPS hosts are the edges
# leaving the container). Where it does not, a checked-in descriptor under
# docs/c4/components/ supplies the view, and every other container is
# listed as not decomposed with the reason, so a missing view is visible.
# ---------------------------------------------------------------------------

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DESCRIPTOR_DIR = _REPO_ROOT / "docs" / "c4" / "components"
_HOST_RE = re.compile(r"https://([a-z0-9][a-z0-9.-]*\.[a-z]{2,})", re.I)

# Owners of containers whose component model lives in another repository. The
# issue there tracks publishing it; until then the container is listed, not faked.
_CROSS_REPO_OWNERS = {
    "example": ("risk-sentinel/sparc", "Rails application", "risk-sentinel/sparc#1206"),
}


def _find_handler_source(handler):
    """The .py file a Lambda `handler` (module.function) names, or None."""
    module = str(handler or "").split(".")[0]
    if not module:
        return None
    matches = sorted(_REPO_ROOT.glob(f"AWS/**/modules/lambda/scripts/{module}.py"))
    return matches[0] if matches else None


def analyze_lambda_source(path, handler):
    """Components of one handler module.

    Returns {name: {"calls": set, "services": set, "hosts": set, "http": bool}}
    plus the entry-point name. A function uses a service only when it creates the
    boto3 client itself or references a module-level client; clients passed in
    as arguments are not attributed, because the source does not say which.
    """
    source = Path(path).read_text(encoding="utf-8")
    tree = ast.parse(source)
    functions = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}

    def client_service(node):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "client" and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "boto3" and node.args
                and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
            return node.args[0].value
        return None

    module_clients = {}
    module_hosts = {}  # module-level constant -> HTTPS hosts named in its value
    for n in tree.body:
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            svc = client_service(n.value)
            if svc:
                module_clients[n.targets[0].id] = svc
            hosts = set(_HOST_RE.findall(ast.get_source_segment(source, n.value) or ""))
            if hosts:
                module_hosts[n.targets[0].id] = hosts

    out = {}
    for name, fn in functions.items():
        info = {"calls": set(), "services": set(), "hosts": set(), "http": False}
        for node in ast.walk(fn):
            svc = client_service(node)
            if svc:
                info["services"].add(svc)
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                if node.id in module_clients:
                    info["services"].add(module_clients[node.id])
                info["hosts"] |= module_hosts.get(node.id, set())
                if node.id in functions and node.id != name:
                    info["calls"].add(node.id)
            if (isinstance(node, ast.Attribute) and node.attr in ("urlopen", "Request")
                    and isinstance(node.value, ast.Attribute) and node.value.attr == "request"):
                info["http"] = True
        segment = ast.get_source_segment(source, fn) or ""
        info["hosts"] |= set(_HOST_RE.findall(segment))
        out[name] = info
    return out, str(handler or "").split(".")[-1]


_SERVICE_LABELS = {
    "secretsmanager": "AWS Secrets Manager", "sns": "Amazon SNS", "s3": "Amazon S3",
    "ses": "Amazon SES", "athena": "Amazon Athena", "ecs": "Amazon ECS",
    "cloudwatch": "Amazon CloudWatch", "glue": "AWS Glue", "sqs": "Amazon SQS",
    "ssm": "AWS Systems Manager", "sts": "AWS STS", "logs": "CloudWatch Logs",
}


def generate_c4_lambda_components(fn_resource):
    """One C4Component view for a Lambda whose source is in this repository."""
    name = fn_resource.values.get("function_name", fn_resource.name)
    handler = fn_resource.values.get("handler")
    path = _find_handler_source(handler)
    if not path:
        return None
    comps, entry = analyze_lambda_source(path, handler)
    rel_path = path.relative_to(_REPO_ROOT)
    view = C4View("C4Component", f"Components: {name}", f"Components: {name} (C4 Level 3)")
    services = sorted({s for c in comps.values() for s in c["services"]})
    hosts = sorted({h for c in comps.values() for h in c["hosts"]})
    generic_http = any(c["http"] and not c["hosts"] for c in comps.values())

    view.open_boundary("Container_Boundary", "fn", f"{name} ({rel_path})")
    for cname in sorted(comps, key=lambda n: (n != entry, n)):
        view.element("Component", c4_id(f"c_{cname}"), cname, "Python function",
                     "Entry point" if cname == entry else None)
    view.close_boundary()
    for svc in services:
        view.element("System_Ext", c4_id(f"svc_{svc}"), _SERVICE_LABELS.get(svc, svc), description=f"boto3 {svc}")
    for host in hosts:
        view.element("System_Ext", c4_id(f"host_{host}"), host, description="HTTPS endpoint named in source")
    if generic_http:
        view.element("System_Ext", "http_env", "HTTPS endpoint from configuration",
                     description="URL supplied at runtime, not named in source")

    for cname, info in sorted(comps.items()):
        src = c4_id(f"c_{cname}")
        for callee in sorted(info["calls"]):
            view.rel(src, c4_id(f"c_{callee}"), "Calls", "in-process")
        for svc in sorted(info["services"]):
            view.rel(src, c4_id(f"svc_{svc}"), "Uses", f"boto3 {svc}")
        for host in sorted(info["hosts"]):
            view.rel(src, c4_id(f"host_{host}"), "Calls", "HTTPS, urllib")
        if info["http"] and not info["hosts"]:
            view.rel(src, "http_env", "Calls", "HTTPS, urllib")
    return view.render(shapes_in_row=2)


def load_descriptors(directory=None):
    """Checked-in component descriptors for containers whose source is not here."""
    directory = Path(directory or _DESCRIPTOR_DIR)
    if not directory.is_dir():
        return {}
    try:
        import yaml  # noqa: PLC0415  (optional: only needed when descriptors exist)
    except ImportError:
        print("Warning: PyYAML unavailable; component descriptors skipped", file=sys.stderr)
        return {}
    out = {}
    for f in sorted(directory.glob("*.yml")):
        data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        if data.get("container"):
            data["_path"] = str(f.relative_to(_REPO_ROOT)) if f.is_relative_to(_REPO_ROOT) else str(f)
            out[data["container"]] = data
    return out


def descriptor_warnings(desc, today=None):
    """Why a descriptor should not be taken at face value, if anything."""
    today = today or datetime.now(timezone.utc).date().isoformat()
    warnings = []
    if not desc.get("reviewed_by"):
        warnings.append("pending maintainer review (no reviewed_by)")
    due = str(desc.get("next_review_date") or "")
    if due and due < today:
        warnings.append(f"review overdue since {due}")
    return warnings


def generate_c4_descriptor_components(desc):
    """A C4Component view from a checked-in descriptor."""
    container = desc["container"]
    view = C4View("C4Component", f"Components: {container} (descriptor)",
                  f"Components: {container} (C4 Level 3, from descriptor)")
    view.open_boundary("Container_Boundary", "ctr",
                       f"{container} ({desc.get('image', '')}:{desc.get('image_tag', '')})")
    for comp in desc.get("components") or []:
        view.element("Component", c4_id(f"c_{comp['name']}"), comp["name"],
                     comp.get("technology", ""), comp.get("description"))
    view.close_boundary()
    names = {c4_id(f"c_{c['name']}") for c in desc.get("components") or []}
    for rel in desc.get("relationships") or []:
        dst = c4_id(f"c_{rel['to']}")
        if dst not in names:
            dst = c4_id(f"ext_{rel['to']}")
            view.element("Container", dst, rel["to"], rel.get("to_technology", "outside this container"))
        view.rel(c4_id(f"c_{rel['from']}"), dst, rel.get("description", "Uses"), rel.get("technology", ""))
    note = [f"*Descriptor `{desc.get('_path', '')}` · source: {desc.get('source', '?')} · written against "
            f"`{desc.get('image', '')}:{desc.get('image_tag', '')}` · reviewed "
            f"{desc.get('reviewed_date') or '—'} by {desc.get('reviewed_by') or '—'} · next review "
            f"{desc.get('next_review_date') or '—'}.*"]
    for w in descriptor_warnings(desc):
        note.append(f"> ⚠️ This descriptor is {w}.")
    return view.render(shapes_in_row=2) + "\n\n" + "\n".join(note)


def generate_c4_components(resources, containers):
    """Every C4 Level 3 view, plus a table of what is not decomposed and why."""
    sections, not_decomposed = [], []
    for fn in _managed(resources, "aws_lambda_function"):
        view = generate_c4_lambda_components(fn)
        if view:
            sections.append(view)
        else:
            not_decomposed.append((fn.values.get("function_name", fn.name), "Lambda",
                                   "handler source not found in this repository"))
    descriptors = load_descriptors()
    for c in containers or []:
        name = c["name"]
        if name in descriptors:
            sections.append(generate_c4_descriptor_components(descriptors[name]))
        elif name in _CROSS_REPO_OWNERS:
            repo, what, issue = _CROSS_REPO_OWNERS[name]
            not_decomposed.append((name, what, f"source is in `{repo}`; its component model is requested in {issue}"))
        else:
            not_decomposed.append((name, "task container", "no parseable source and no descriptor"))
    for d in descriptors:
        if d not in {c["name"] for c in containers or []}:
            print(f"Warning: descriptor for '{d}' matches no deployed container", file=sys.stderr)
    table = ["## Not decomposed (C4 Level 3)", "",
             "Containers with no component view, and why. Listed rather than silently absent.", "",
             "| Container | Kind | Why no component view |", "|---|---|---|"]
    table += [f"| `{n}` | {k} | {why} |" for n, k, why in not_decomposed] or ["| — | — | every container is decomposed |"]
    return "\n\n".join(sections + ["\n".join(table)])


def generate_data_access(resources, iam_statements):
    """C4 bite: ECS task role access to S3 / Secrets / ECR with IAM grants.

    Each group is collapsed when numerous; edges carry the IAM action and an
    abbreviated (account/region-free) ARN. Returns '' when nothing applies.
    """
    ecs = next((r for r in resources if r.type in
                ("aws_ecs_service", "aws_ecs_cluster")), None)
    secrets = [r for r in resources if r.type == "aws_secretsmanager_secret"]
    buckets = [r for r in resources if r.type == "aws_s3_bucket"]
    repos = [r for r in resources if r.type == "aws_ecr_repository"]
    if not ecs or not (secrets or buckets or repos):
        return ""

    eid = make_node_id(ecs)
    lines = [
        "## Data & Secrets Access (supplementary, not a C4 level)",
        "",
        _MERMAID_FENCE,
        _GRAPH_LR,
        f'    {eid}["ECS Task Role"]',
        "",
    ]

    for noun, rs in (("Secrets Manager", secrets), ("S3 Buckets", buckets),
                     ("ECR Repos", repos)):
        if not rs:
            continue
        if len(rs) > 3:
            # Collapsed group: one node, a representative action, no per-ARN.
            nid = "grp_" + "".join(c if c.isalnum() else "_" for c in noun.lower())
            lines.append(f'    {nid}["{_esc(noun)} ({len(rs)})"]')
            action = next((a for a in (iam_summary_for(r, iam_statements)[0]
                                       for r in rs) if a), None)
            lines.append(f"    {eid} -->|{_esc(_edge_label(action=action, fallback='IAM role'))}| {nid}")
        else:
            # Few resources: an accurate per-resource action + abbreviated ARN.
            for r in rs:
                nid = make_node_id(r)
                lines.append(f'    {nid}["{_esc(make_label(r))}"]')
                action, _tmpl, arn = iam_summary_for(r, iam_statements)
                lbl = _edge_label(action=action, arn_abbrev=arn, fallback="IAM role")
                lines.append(f"    {eid} -->|{_esc(lbl)}| {nid}")

    lines.append("")
    lines.append(f"    style {eid} fill:#1f3a5f,stroke:#58a6ff,color:#c9d1d9")
    lines.append("```")
    return "\n".join(lines)


def generate_observability(resources):
    """Collapsed monitoring bite: CloudWatch (N alarms) -> SNS, Flow Logs."""
    alarms = [r for r in resources if r.type == "aws_cloudwatch_metric_alarm"]
    dash = [r for r in resources if r.type == "aws_cloudwatch_dashboard"]
    flow = [r for r in resources if r.type == "aws_flow_log"]
    sns = [r for r in resources if r.type == "aws_sns_topic"]
    if not (alarms or dash or flow or sns):
        return ""

    lines = ["## Observability (supplementary, not a C4 level)", "", _MERMAID_FENCE, _GRAPH_LR]
    if alarms:
        lines.append(f'    obs_alarms["CloudWatch ({len(alarms)} alarms)"]')
    if dash:
        lines.append('    obs_dash["CloudWatch Dashboard"]')
    if flow:
        flabel = f"VPC Flow Logs ({len(flow)})" if len(flow) > 1 else "VPC Flow Logs"
        lines.append(f'    obs_flow["{flabel}"]')
    sns_nodes = collapse_group(sns, "SNS Topics")
    for snid, label in sns_nodes:
        lines.append(f'    {snid}["{_esc(label)}"]')

    if alarms and sns_nodes:
        for snid, _ in sns_nodes:
            lines.append(f"    obs_alarms -->|Notify| {snid}")

    lines.append("```")
    return "\n".join(lines)


def _clean_sg(sg_label):
    """'SG: example-rds-sg-2026...' -> 'example-rds-sg' for the table."""
    s = sg_label.replace("SG: ", "")
    return re.sub(r"-?\d{6,}.*$", "", s).rstrip("-")  # NOSONAR S8786 — bounded short SG label; ".*$" always matches, so no catastrophic-backtracking path (#526)


def _md_escape(text):
    """Escape a value for a Markdown table cell."""
    return str(text).replace("|", "\\|").replace("\n", " ")


def generate_boundary_reference(resources, connections, listener_map,  # NOSONAR S3776 (#526): inherent complexity in tested tooling; refactoring solely for the metric risks behavior change without benefit
                                datastore_tls, iam_statements):
    """Printable boundary table (FedRAMP SC-7): every inter-component edge."""
    rows = []  # (src_dst, port, proto, tls, sg_pair, arn, action)

    rds_tls = any(r.type == "aws_db_instance" and make_node_id(r) in datastore_tls
                  for r in resources)
    redis_tls = any(r.type == "aws_elasticache_replication_group"
                    and make_node_id(r) in datastore_tls for r in resources)

    # Public ingress (ALB listener)
    for r in resources:
        if r.type == "aws_lb":
            meta = listener_map.get(make_node_id(r))
            if meta and meta.get("port"):
                rows.append(("Internet → ALB", str(meta["port"]),
                             meta.get("protocol") or "—", meta.get("tls") or "—",
                             "0.0.0.0/0 → ALB SG", "—", "—"))

    # Network boundaries (SG flows)
    for c in connections:
        if not (c.port and c.src_sg and c.dst_sg):
            continue
        tls = "—"
        if ((str(c.port) == "5432" and rds_tls)
                or (str(c.port) == "6379" and redis_tls)):
            tls = "TLS"
        rows.append((f"{_clean_sg(c.src_sg)} → {_clean_sg(c.dst_sg)}", str(c.port),
                     c.protocol or "—", tls, f"{c.src_sg} → {c.dst_sg}", "—", "—"))

    # Data access (IAM grants over data stores)
    for r in resources:
        if r.type in ("aws_secretsmanager_secret", "aws_s3_bucket",
                      "aws_ecr_repository"):
            action, tmpl, _ = iam_summary_for(r, iam_statements)
            if action:
                rows.append((f"ECS Task → {make_label(r)}", "—", "—", "—", "—",
                             tmpl or "—", action))

    if not rows:
        return ""

    rows = sorted(set(rows))
    header = (
        "## Boundary Reference (FedRAMP SC-7)\n\n"
        "| Source → Dest | Port | Protocol | TLS | Source SG → Dest SG "
        "| ARN Template | IAM Action |\n"
        "| --- | --- | --- | --- | --- | --- | --- |"
    )
    body = "\n".join("| " + " | ".join(_md_escape(x) for x in row) + " |"
                     for row in rows)
    return header + "\n" + body


# ---------------------------------------------------------------------------
# Machine-readable boundary export (Phase B / #347)
#
# Emits the same data the Boundary Reference table renders, but as a stable
# JSON keyed by an SSP-component title substring so assemble_ssp.py can attach
# native OSCAL protocols[]/port-ranges[] + props[] to the matching components.
# ---------------------------------------------------------------------------

# Logical component -> (terraform types, SSP component title substring, protocol name).
# title-match is matched (case-insensitive substring) against the CDEF-derived
# SSP component titles, e.g. "AWS Application Load Balancer", "AWS RDS PostgreSQL".
_BOUNDARY_COMPONENTS = [
    ("alb", ("aws_lb",), "Application Load Balancer", "https"),
    ("ecs", ("aws_ecs_service", "aws_ecs_cluster"), "ECS Fargate", "http"),
    ("rds", ("aws_db_instance", "aws_rds_cluster"), "RDS", "postgresql"),
    ("redis", ("aws_elasticache_replication_group",), "ElastiCache", "redis"),
]

# Data store type -> SSP component title substring for access-grant attachment.
_STORE_TITLE_MATCH = {
    "aws_secretsmanager_secret": "Secrets Manager",
    "aws_s3_bucket": "S3",
    "aws_ecr_repository": "Elastic Container Registry",
}


def build_boundary_protection(resources, listener_map, datastore_tls,  # NOSONAR S3776 (#526): inherent complexity in tested tooling; refactoring solely for the metric risks behavior change without benefit
                              containers, iam_statements):
    """Build the boundary-protection dict for OSCAL SSP ingestion.

    Reuses the Phase A extractors; output is deterministic (callers should
    json.dump with sort_keys=True). Account/region appear only as <account>/
    <region> placeholders, never a real account id.
    """
    rds_tls = any(r.type == "aws_db_instance" and make_node_id(r) in datastore_tls
                  for r in resources)
    redis_tls = any(r.type == "aws_elasticache_replication_group"
                    and make_node_id(r) in datastore_tls for r in resources)

    # Resolve the ALB listener port/protocol/tls (forward listener wins).
    alb = next((r for r in resources if r.type == "aws_lb"), None)
    alb_meta = listener_map.get(make_node_id(alb)) if alb else None

    # Container ports keyed by role (nginx faces ALB on its first port).
    proxy = app = heimdall = None
    if containers:
        proxy, app, heimdall, _nodes = _pick_containers(containers)

    components = []
    for key, types, title_match, proto_name in _BOUNDARY_COMPONENTS:
        present = [r for r in resources if r.type in types]
        if not present:
            continue
        protocols = []
        if key == "alb" and alb_meta and alb_meta.get("port"):
            protocols.append(_proto(proto_name, alb_meta["port"],
                                    alb_meta.get("tls")))
        elif key == "ecs":
            # The ALB-facing container port (nginx :8080), else default 8080.
            port = (proxy[1]["ports"][0] if proxy and proxy[1]["ports"] else 8080)
            protocols.append(_proto(proto_name, port, None))
        elif key == "rds":
            protocols.append(_proto(proto_name, 5432, "TLS" if rds_tls else None))
        elif key == "redis":
            protocols.append(_proto(proto_name, 6379, "TLS" if redis_tls else None))
        if not protocols:
            continue
        entry = {"key": key, "title-match": title_match, "protocols": protocols}
        if key == "ecs":
            entry["access-grants"] = _access_grants(resources, iam_statements)
        components.append(entry)

    components.sort(key=lambda e: e["key"])
    return {"boundary-protection": {
        "generated-from": "terraform-state",
        "components": components,
    }}


def _proto(name, port, tls):
    """One OSCAL-friendly protocol record with a single port-range."""
    p = int(port) if str(port).isdigit() else port
    rec = {"name": name, "transport": "TCP", "start": p, "end": p}
    if tls:
        rec["tls"] = tls
    return rec


def _access_grants(resources, iam_statements):
    """IAM grants the ECS task role holds over each data store (sorted)."""
    grants = []
    for r in resources:
        match = _STORE_TITLE_MATCH.get(r.type)
        if not match:
            continue
        action, tmpl, _abbrev = iam_summary_for(r, iam_statements)
        if action:
            grants.append({"to-title-match": match, "action": action,
                           "arn": tmpl or "*"})
    grants.sort(key=lambda g: (g["to-title-match"], g["action"], g["arn"]))
    return grants


def generate_network_topology(resources, connections, datastore_tls=None):  # NOSONAR S3776 (#526): inherent complexity in tested tooling; refactoring solely for the metric risks behavior change without benefit
    """Generate security group chain / network topology diagram."""
    # Collect security groups
    sgs = [r for r in resources if r.type in ("aws_security_group",
                                               "azurerm_network_security_group")]
    if not sgs:
        return ""

    lines = [
        "## Security Architecture (supplementary, not a C4 level)",
        "",
        _MERMAID_FENCE,
        _GRAPH_LR,
    ]

    # Build SG subgraph with ingress rules
    lines.append('    subgraph Network["Network Security"]')
    for sg in sgs:
        nid = make_node_id(sg)
        label = make_label(sg)
        # Extract ingress rules summary
        ingress = sg.values.get("ingress", [])
        rule_summary = _summarize_sg_rules(ingress)
        if rule_summary:
            label += f"<br/>{rule_summary}"
        lines.append(f'        {nid}["{_esc(label)}"]')
    lines.append(_MERMAID_END)

    # Draw SG chain connections (only SG-to-SG, not resource-to-SG refs)
    sg_types = ("aws_security_group", "aws_security_group_rule",
                "azurerm_network_security_group")
    sg_connections = [c for c in connections
                      if c.src.type in sg_types and c.dst.type in sg_types
                      and c.label]  # Only labeled connections (port rules)

    # TLS-enforced ports get a TLS annotation on the SG edge (additive)
    tls_present = bool(datastore_tls)
    rds_tls = tls_present and any(
        r.type == "aws_db_instance" and make_node_id(r) in datastore_tls
        for r in resources)
    redis_tls = tls_present and any(
        r.type == "aws_elasticache_replication_group" and make_node_id(r) in datastore_tls
        for r in resources)

    seen = set()
    for c in sg_connections:
        src_id = make_node_id(c.src)
        dst_id = make_node_id(c.dst)
        key = (src_id, dst_id)
        if key not in seen:
            seen.add(key)
            label = c.label
            if (rds_tls and "5432" in str(c.port)) or (redis_tls and "6379" in str(c.port)):
                label = f"{label} TLS"
            lines.append(f"    {src_id} -->|{_esc(label)}| {dst_id}")

    # Collect secrets and IAM info
    secrets = [r for r in resources if r.type in ("aws_secretsmanager_secret",
                                                   "azurerm_key_vault_secret",
                                                   "azurerm_key_vault")]
    monitors = [r for r in resources
                if r.type in ("aws_cloudwatch_metric_alarm", "aws_flow_log",
                              "aws_cloudwatch_dashboard")]

    if secrets:
        lines.append("")
        lines.append('    subgraph Secrets["Secrets Management"]')
        for s in secrets[:6]:  # Limit to avoid diagram clutter
            nid = make_node_id(s)
            label = make_label(s)
            lines.append(f'        {nid}["{_esc(label)}"]')
        lines.append(_MERMAID_END)

    if monitors:
        lines.append("")
        lines.append('    subgraph Monitoring["Monitoring"]')
        for m in monitors[:6]:
            nid = make_node_id(m)
            label = make_label(m)
            lines.append(f'        {nid}["{_esc(label)}"]')
        lines.append(_MERMAID_END)

    # Styles
    lines.append("")
    lines.append("    style Network fill:#2d333b,stroke:#58a6ff,color:#c9d1d9")
    if secrets:
        lines.append("    style Secrets fill:#2d333b,stroke:#f0883e,color:#c9d1d9")
    if monitors:
        lines.append("    style Monitoring fill:#2d333b,stroke:#a371f7,color:#c9d1d9")

    lines.append("```")
    return "\n".join(lines)


def _summarize_sg_rules(rules):
    """Summarize ingress rules into a compact label."""
    if not isinstance(rules, list):
        return ""
    parts = []
    for rule in rules[:4]:  # Limit display
        if not isinstance(rule, dict):
            continue
        from_port = rule.get("from_port", 0)
        to_port = rule.get("to_port", 0)
        cidrs = rule.get("cidr_blocks", [])
        sgs = rule.get("security_groups", [])

        port_str = str(from_port) if from_port == to_port else f"{from_port}-{to_port}"

        if sgs:
            parts.append(f"IN: {port_str} from SG")
        elif cidrs:
            cidr_str = ", ".join(str(c) for c in cidrs[:2])
            parts.append(f"IN: {port_str} from {cidr_str}")

    return "<br/>".join(parts)


def generate_module_dependency(resources):
    """Generate module dependency graph from cross-module references."""
    deps = detect_module_dependencies(resources)
    modules = sorted({r.module for r in resources if r.module != "root"})

    if not modules:
        return ""

    lines = [
        "## Module Dependency Graph (supplementary, not a C4 level)",
        "",
        _MERMAID_FENCE,
        "graph TD",
    ]

    # Module category for coloring
    module_categories = {
        "networking": "networking",
        "ecr": "registry",
        "acm": "security",
        "kms": "security",
        "s3": "data",
        "secrets": "security",
        "iam": "security",
        "rds": "data",
        "alb": "lb",
        "logging": "monitoring",
        "route53": "dns",
        "ecs_fargate": "compute",
        "ecs": "compute",
        "heimdall": "compute",
        "elasticache": "data",
        "sns": "monitoring",
        "cloudwatch": "monitoring",
    }

    for mod in modules:
        # Count resources in this module
        count = sum(1 for r in resources if r.module == mod)
        mod_id = "".join(c if c.isalnum() else "_" for c in mod)
        lines.append(f'    {mod_id}["{mod}<br/>({count} resources)"]')

    lines.append("")

    for src, dst in deps:
        src_id = "".join(c if c.isalnum() else "_" for c in src)
        dst_id = "".join(c if c.isalnum() else "_" for c in dst)
        lines.append(f"    {dst_id} --> {src_id}")

    # Apply styles based on module category
    lines.append("")
    for mod in modules:
        mod_id = "".join(c if c.isalnum() else "_" for c in mod)
        # Match module name to category
        base_mod = mod.split(".")[-1].split("[")[0]
        cat = module_categories.get(base_mod, "compute")
        style = CATEGORY_STYLES.get(cat, "fill:#2d333b,stroke:#8b949e,color:#c9d1d9")
        lines.append(f"    style {mod_id} {style}")

    lines.append("```")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Document assembly
# ---------------------------------------------------------------------------


def assemble_document(diagrams, pattern, resource_count, connection_count):
    """Combine diagrams into a single markdown document."""
    pattern_label = PATTERN_NAMES.get(pattern, pattern.upper())
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    sections = [
        f"# SPARC {pattern_label} — Architecture Diagram",
        "",
    ]

    for diagram in diagrams:
        if diagram:
            sections.append(diagram)
            sections.append("")

    sections.append("---")
    sections.append(
        f"*Auto-generated from Terraform state on {timestamp}. "
        f"{resource_count} resources, {connection_count} connections detected. "
        f"Do not edit manually.*"
    )
    sections.append("")

    return "\n".join(sections)


# ---------------------------------------------------------------------------
# GitHub Step Summary
# ---------------------------------------------------------------------------


def write_step_summary(content):
    """Write content to GitHub Actions step summary."""
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        print("Warning: GITHUB_STEP_SUMMARY not set, skipping", file=sys.stderr)
        return
    with open(summary_path, "a") as f:
        f.write(content)
        f.write("\n")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main():
    parser = argparse.ArgumentParser(
        description="Generate Mermaid architecture diagrams from Terraform state JSON."
    )
    parser.add_argument(
        "--state-json", required=True,
        help="Path to terraform show -json output",
    )
    parser.add_argument(
        "--output",
        help="Output markdown file path (e.g. docs/c4/ecs-architecture.md)",
    )
    parser.add_argument(
        "--boundary-json",
        help="Also write a machine-readable boundary-protection.json for OSCAL "
             "SSP ingestion (Phase B / #347)",
    )
    parser.add_argument(
        "--pattern", choices=["ecs", "ec2", "azure-vm"],
        help="Infrastructure pattern (auto-detected if omitted)",
    )
    parser.add_argument(
        "--github-step-summary", action="store_true",
        help="Write diagrams to GitHub Actions step summary",
    )
    parser.add_argument(
        "--strict-coverage", action="store_true",
        help="Fail (exit 3) when a managed resource type is neither registered "
             "nor in IGNORED_TYPES, before writing any output (#759). Use on "
             "plan/PR checks. Without it, gaps are reported but do not fail, "
             "which is what the post-apply diagram refresh needs.",
    )
    parser.add_argument(
        "--allow-empty", action="store_true",
        help="Exit 0 (no-op) instead of failing when the state has no resources. "
             "Default is to fail loudly so a broken state capture can't silently "
             "leave a stale/empty diagram in place (#358).",
    )
    args = parser.parse_args()

    if not args.output and not args.boundary_json:
        parser.error("at least one of --output or --boundary-json is required")

    # Parse state
    state = parse_state(args.state_json)
    resources = extract_resources(state)

    if not resources:
        if args.allow_empty:
            print("Warning: no resources found in state JSON — "
                  "exiting 0 (--allow-empty)", file=sys.stderr)
            sys.exit(0)
        print("ERROR: no resources found in state JSON. Refusing to write an "
              "empty diagram (this usually means a broken/empty terraform show "
              "-json capture). Pass --allow-empty to override.", file=sys.stderr)
        sys.exit(1)

    # Detect pattern
    pattern = args.pattern or detect_pattern(resources)
    print(f"Pattern: {pattern}", file=sys.stderr)

    # Classify and detect connections
    classified = classify_resources(resources)

    # Coverage gate (#759): report every managed type the diagrams cannot place.
    gaps = unregistered_types(resources)
    if gaps:
        listing = ", ".join(f"{t} ({n})" for t, n in gaps.items())
        print(f"Coverage: {len(gaps)} unregistered resource type(s): {listing}",
              file=sys.stderr)
        print("  Register each in RESOURCE_REGISTRY, or add it to IGNORED_TYPES "
              "with a reason.", file=sys.stderr)
        if args.strict_coverage:
            print(f"::error::Diagram coverage: {len(gaps)} unregistered resource "
                  f"type(s): {listing}")
            sys.exit(3)
        print(f"::warning::Diagram coverage: {len(gaps)} unregistered resource "
              f"type(s): {listing}")
    else:
        print("Coverage: every managed resource type is registered or ignored",
              file=sys.stderr)

    connections = detect_connections(resources)

    # Enrichment passes (ports / protocols / TLS / ARN templates / IAM actions)
    listener_map = extract_listener_map(resources)
    datastore_tls = extract_datastore_tls(resources)
    containers = extract_task_containers(resources)
    iam_statements = extract_iam_statements(resources)

    total_resources = len(resources)
    total_connections = len(connections)

    print(f"Resources: {total_resources}", file=sys.stderr)
    print(f"Connections: {total_connections}", file=sys.stderr)
    for cat in CATEGORY_ORDER:
        count = len(classified.get(cat, []))
        if count:
            print(f"  {CATEGORY_LABELS.get(cat, cat)}: {count}", file=sys.stderr)

    # Generate diagrams — small, focused C4 "bites" plus an auditor table
    role_stmts = role_statements(resources)
    diagrams = [
        generate_c4_landscape(resources),
        generate_c4_context(resources, pattern),
        generate_c4_containers_request(resources, pattern, listener_map, containers,
                                       datastore_tls, role_stmts),
        generate_c4_containers_background(resources, pattern, role_stmts),
        generate_c4_deployment(resources, pattern, containers),
        generate_c4_components(resources, containers),
        generate_data_access(resources, iam_statements),
        generate_network_topology(resources, connections, datastore_tls),
        generate_observability(resources),
        generate_boundary_reference(resources, connections, listener_map,
                                    datastore_tls, iam_statements),
        generate_module_dependency(resources),
    ]

    # Assemble document
    doc = assemble_document(diagrams, pattern, total_resources, total_connections)

    # Write markdown output
    if args.output:
        os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
        with open(args.output, "w") as f:
            f.write(doc)
        print(f"Wrote {args.output}", file=sys.stderr)

    # Write machine-readable boundary-protection.json (Phase B / #347)
    if args.boundary_json:
        boundary = build_boundary_protection(resources, listener_map,
                                             datastore_tls, containers,
                                             iam_statements)
        os.makedirs(os.path.dirname(args.boundary_json) or ".", exist_ok=True)
        with open(args.boundary_json, "w") as f:
            json.dump(boundary, f, indent=2, sort_keys=True)
            f.write("\n")
        print(f"Wrote {args.boundary_json}", file=sys.stderr)

    # GitHub step summary
    if args.github_step_summary:
        write_step_summary(doc)
        print("Wrote GitHub step summary", file=sys.stderr)


if __name__ == "__main__":
    main()
