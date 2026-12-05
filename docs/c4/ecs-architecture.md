# SPARC ECS Fargate — Architecture Diagram

## System Landscape

```mermaid
C4Context
  title System Landscape: repositories with an identity in this account
  Enterprise_Boundary(estate, "Risk Sentinel estate") {
    System(sparc_platform, "SPARC Platform (this account)", "Runtime deployed by this repository")
    SystemDb(evidence, "Evidence store", "S3 your-security-artifacts-bucket, canonical per-repository layout")
    System(repo_container_build_sign, "container-build-sign", "container-build-sign-ecr-push, container-build-sign-sca-rollup, conta…")
    System(repo_dev_sec_ops_baseline, "dev-sec-ops-baseline", "evidence-store-read, profile-evidence-emit")
    System(repo_sparc, "sparc", "ci-cd-trust, profile-evidence-emit, sparc-app-ci-publish-evidence, sp…")
    System(repo_sparc_horizon, "sparc-horizon", "sparc-horizon-evidence-emit, sparc-horizon-image-publish")
    System(repo_sparc_iac, "sparc-iac", "ci-cd-trust, cis-rhel9-golden-ami-build, profile-evidence-emit, sparc…")
    System(repo_sparc_validate, "sparc-validate", "compliance-scanning, db-compliance-scanner-runner-orchestration, db-c…")
    System(fleet, "Evidence producer fleet (21 repositories)", "One write-only emit role each; aws:// profiles also a read-only scan role")
  }
  Rel(repo_container_build_sign, evidence, "Writes evidence", "OIDC to STS, S3 PutObject")
  Rel(repo_dev_sec_ops_baseline, evidence, "Writes evidence", "OIDC to STS, S3 PutObject")
  Rel(repo_dev_sec_ops_baseline, evidence, "Reads evidence", "OIDC to STS, S3 GetObject")
  Rel(repo_sparc, evidence, "Writes evidence", "OIDC to STS, S3 PutObject")
  Rel(repo_sparc, sparc_platform, "Deploys", "OIDC to STS, Terraform")
  Rel(repo_sparc_horizon, evidence, "Writes evidence", "OIDC to STS, S3 PutObject")
  Rel(repo_sparc_iac, evidence, "Writes evidence", "OIDC to STS, S3 PutObject")
  Rel(repo_sparc_iac, sparc_platform, "Deploys", "OIDC to STS, Terraform")
  Rel(repo_sparc_validate, evidence, "Writes evidence", "OIDC to STS, S3 PutObject")
  Rel(repo_sparc_validate, evidence, "Reads evidence", "OIDC to STS, S3 GetObject")
  Rel(repo_sparc_validate, sparc_platform, "Scans", "OIDC to STS, AWS read APIs")
  Rel(fleet, evidence, "Writes evidence", "OIDC to STS, S3 PutObject")
  Rel(fleet, sparc_platform, "Scans (read-only)", "OIDC to STS, AWS read APIs")
  UpdateLayoutConfig($c4ShapeInRow="2", $c4BoundaryInRow="1")
```

| Element | C4 type | Meaning |
|---|---|---|
| `System` | Software system | The system in scope |
| `SystemDb` | Software system (data) | A shared data store at system scope |
| `Boundary` | Boundary | Dashed outline grouping what is inside it |
| `Rel` | Relationship | Arrow labelled intent [technology] |

| Repository | Drawn as | Identities in this account (role Purpose) |
|---|---|---|
| `NIST-800-53-Profile` | fleet | profile-evidence-emit |
| `aws-config` | fleet | profile-evidence-emit |
| `aws-conformance-packs` | fleet | profile-evidence-emit |
| `checkov-aws-baseline` | fleet | profile-evidence-emit |
| `checkov-azure-baseline` | fleet | profile-evidence-emit |
| `cis-aws-compute-baseline` | fleet | profile-compliance-scan, profile-evidence-emit |
| `cis-aws-database-baseline` | fleet | profile-compliance-scan, profile-evidence-emit |
| `cis-aws-end-user-compute-baseline` | fleet | profile-compliance-scan, profile-evidence-emit |
| `cis-aws-foundations-baseline` | fleet | profile-compliance-scan, profile-evidence-emit |
| `cis-aws-storage-baseline` | fleet | profile-compliance-scan, profile-evidence-emit |
| `cis-docker-baseline` | fleet | profile-evidence-emit |
| `cis-nginx-baseline` | fleet | profile-evidence-emit |
| `cis-postgresql-baseline` | fleet | profile-evidence-emit |
| `cis-rhel-9-baseline` | fleet | profile-evidence-emit |
| `container-build-sign` | own system | container-build-sign-ecr-push, container-build-sign-sca-rollup, container-build-sign-sca-rollup-aggregate, profile-evidence-emit |
| `dev-sec-ops-baseline` | own system | evidence-store-read, profile-evidence-emit |
| `rs-aws-ecs-fargate-baseline` | fleet | profile-compliance-scan, profile-evidence-emit |
| `rs-aws-secrets-baseline` | fleet | profile-compliance-scan, profile-evidence-emit |
| `rs-cloudtrail-baseline` | fleet | profile-compliance-scan, profile-evidence-emit |
| `security-automation-skills` | fleet | profile-evidence-emit |
| `sparc` | own system | ci-cd-trust, profile-evidence-emit, sparc-app-ci-publish-evidence, sparc-app-sca-emit |
| `sparc-dast` | fleet | profile-evidence-emit |
| `sparc-horizon` | own system | sparc-horizon-evidence-emit, sparc-horizon-image-publish |
| `sparc-iac` | own system | ci-cd-trust, cis-rhel9-golden-ami-build, profile-evidence-emit, sparc-iac-sonarqube-hdf-emit |
| `sparc-iac-template` | fleet | profile-evidence-emit |
| `sparc-validate` | own system | compliance-scanning, db-compliance-scanner-runner-orchestration, db-compliance-scanning, evidence-store-read, profile-evidence-emit, sparc-validate-mode-b-discovery, sparc-validate-sca-rollup |
| `stig-aws-ecr-baseline` | fleet | profile-compliance-scan, profile-evidence-emit |

## System Context (C4 Level 1)

```mermaid
C4Context
  title System Context: SPARC (ECS Fargate)
  Person(user, "SPARC User", "Assessor or system owner, via browser")
  Person(operator, "Operator", "Changes infrastructure through CI/CD")
  Enterprise_Boundary(cloud, "AWS account (us-east-1)") {
    System(sparc, "SPARC Platform", "Compliance evidence and OSCAL authoring on ECS Fargate")
  }
  System_Ext(gha, "GitHub Actions", "CI/CD, federated through OIDC")
  System_Ext(mail, "Email", "Outbound notices and inbound mail via SES")
  System_Ext(producers, "Evidence producers (26 repositories)", "Emit HDF evidence, one write-only role each")
  System_Ext(profiles, "Profile repositories (9)", "Self-test scans, one read-only role each")
  Rel(user, sparc, "Uses", "HTTPS:443 TLS1.2+")
  Rel(operator, gha, "Merges changes", "Git")
  Rel(gha, sparc, "Plans and applies", "OIDC to STS, Terraform")
  Rel(sparc, mail, "Sends notices", "SES SMTP, STARTTLS")
  Rel(mail, sparc, "Delivers inbound mail", "SES receipt rule")
  Rel(producers, sparc, "Write evidence", "OIDC to STS, S3 PutObject, SSE-KMS")
  Rel(profiles, sparc, "Scan (read-only)", "OIDC to STS, AWS read APIs")
  UpdateLayoutConfig($c4ShapeInRow="3", $c4BoundaryInRow="1")
```

| Element | C4 type | Meaning |
|---|---|---|
| `Person` | Person | A human user of the system |
| `System` | Software system | The system in scope |
| `System_Ext` | External system | Outside this boundary; not deployed by this repository |
| `Boundary` | Boundary | Dashed outline grouping what is inside it |
| `Rel` | Relationship | Arrow labelled intent [technology] |

## Containers: request path (C4 Level 2)

```mermaid
C4Container
  title Containers, request path: SPARC (ECS Fargate)
  Person(user, "SPARC User")
  System_Boundary(sparc, "SPARC Platform") {
    Container(alb, "Application Load Balancer", "AWS ALB + WAFv2", "TLS termination, WAF, TLS1.2+")
    Container_Boundary(task, "ECS task: example") {
      Container(task_sparc_prod_nginx, "example-nginx", "example-nginx", ":8080")
      Container(task_sparc_prod, "example", "example", ":3000")
      Container(task_sparc_prod_heimdall, "example-heimdall", "heimdall2", ":3001")
    }
    ContainerDb(rds_aws_db_instance_main, "example-db", "RDS postgres 15.17")
    ContainerDb(s3_aws_s3_bucket_uploads, "example-uploads", "S3")
    ContainerDb(secrets, "example/admin-credentials", "Secrets Manager")
  }
  Rel(user, alb, "Uses", "HTTPS:443 TLS1.2+")
  Rel(alb, task_sparc_prod_nginx, "Forwards to", "HTTP:8080")
  Rel(task_sparc_prod_nginx, task_sparc_prod, "Proxies to", "HTTP:3000 localhost")
  Rel(task_sparc_prod_nginx, task_sparc_prod_heimdall, "Proxies to", "HTTP:3001 localhost, Host: heimdall.example.com")
  Rel(task_sparc_prod, rds_aws_db_instance_main, "Reads and writes", "PostgreSQL:5432")
  Rel(task_sparc_prod, s3_aws_s3_bucket_uploads, "Uses", "S3 API: PutObject +3")
  Rel(task_sparc_prod, secrets, "Uses", "Secrets Manager API: UpdateSecretVersionStage +1")
  UpdateLayoutConfig($c4ShapeInRow="3", $c4BoundaryInRow="1")
```

| Element | C4 type | Meaning |
|---|---|---|
| `Person` | Person | A human user of the system |
| `Container` | Container | A separately running unit: a task container or a function |
| `ContainerDb` | Container (data) | A data store |
| `Boundary` | Boundary | Dashed outline grouping what is inside it |
| `Rel` | Relationship | Arrow labelled intent [technology] |

## Containers: background jobs and analytics (C4 Level 2)

```mermaid
C4Container
  title Containers, background jobs and analytics: SPARC (ECS Fargate)
  System_Ext(EventBridge_Scheduler, "EventBridge Scheduler", "AWS-managed trigger")
  System_Ext(EventBridge_rule, "EventBridge rule", "AWS-managed trigger")
  System_Ext(SES_receipt_rule, "SES receipt rule", "AWS-managed trigger")
  System_Ext(Secrets_Manager_rotation, "Secrets Manager rotation", "AWS-managed trigger")
  System_Boundary(sparc, "SPARC Platform") {
    Container(lambda_aws_lambda_function_admin_rotation, "example-admin-rotation", "Lambda, python3.12", "Rotates SPARC admin credentials via Secrets Manager + the S…")
    ContainerDb(lambda_aws_sqs_queue_admin_rotation_dlq, "example-admin-rotation-dlq", "SQS")
    ContainerDb(secrets_aws_secretsmanager_secret_admin, "example/admin-credentials", "Secrets Manager")
    ContainerDb(secrets_aws_secretsmanager_secret_rotation_lambda_token, "example/rotation-lambda-token", "Secrets Manager")
    Container(lambda_aws_lambda_function_hibernate_watchdog, "example-hibernate-watchdog", "Lambda, python3.12", "Desired-state hibernate/wake watchdog")
    ContainerDb(secrets_aws_secretsmanager_secret_hibernate_watchdog_gh_app, "example/hibernate-watchdog-gh-app", "Secrets Manager")
    Container(lambda_aws_lambda_function_image_pin_guard, "example-image-pin-guard", "Lambda, python3.12", "Tags the images the ECS service runs so ECR lifecycle rules…")
    Container(lambda_aws_lambda_function_secret_alert, "example-secret-alert", "Lambda, python3.12", "Identity-enriched SNS notifications for app-secrets access…")
    Container(lambda_aws_lambda_function_ses_forwarder, "example-ses-forwarder", "Lambda, python3.12", "Forward SES-received mail for example.com to the conf…")
    Container(lambda_aws_lambda_function_write_metrics, "example-write-metrics", "Lambda, python3.12")
    ContainerDb(athena_aws_athena_workgroup_this, "example-write-metrics", "Athena")
    ContainerDb(glue_aws_glue_catalog_database_this, "sparc_prod_write_metrics", "Glue Data Catalog")
    ContainerDb(logging_aws_s3_bucket_audit_logs, "example-audit-logs", "S3")
    ContainerDb(s3_aws_s3_bucket_write_metrics, "example-write-metrics-data-[account]-us-east-1", "S3")
    ContainerDb(sns_aws_sns_topic_alarms, "example-alarms", "SNS")
  }
  Rel(Secrets_Manager_rotation, lambda_aws_lambda_function_admin_rotation, "Invokes", "rotation schedule")
  Rel(EventBridge_Scheduler, lambda_aws_lambda_function_hibernate_watchdog, "Invokes", "rate(5 minutes)")
  Rel(EventBridge_rule, lambda_aws_lambda_function_image_pin_guard, "Invokes", "event pattern")
  Rel(EventBridge_Scheduler, lambda_aws_lambda_function_image_pin_guard, "Invokes", "cron(0 6 ? * SUN *)")
  Rel(SES_receipt_rule, lambda_aws_lambda_function_ses_forwarder, "Invokes", "inbound mail")
  Rel(EventBridge_rule, lambda_aws_lambda_function_write_metrics, "Invokes", "cron(0 4 * * ? *)")
  Rel(EventBridge_rule, lambda_aws_lambda_function_write_metrics, "Invokes", "cron(20 3 * * ? *)")
  Rel(lambda_aws_lambda_function_admin_rotation, lambda_aws_sqs_queue_admin_rotation_dlq, "Uses", "SQS API: SendMessage")
  Rel(lambda_aws_lambda_function_admin_rotation, secrets_aws_secretsmanager_secret_admin, "Uses", "Secrets Manager API: UpdateSecretVersionStage +3")
  Rel(lambda_aws_lambda_function_admin_rotation, secrets_aws_secretsmanager_secret_rotation_lambda_token, "Uses", "Secrets Manager API: GetSecretValue")
  Rel(lambda_aws_lambda_function_admin_rotation, sns_aws_sns_topic_alarms, "Uses", "SNS API: Publish")
  Rel(lambda_aws_lambda_function_hibernate_watchdog, secrets_aws_secretsmanager_secret_hibernate_watchdog_gh_app, "Uses", "Secrets Manager API: GetSecretValue")
  Rel(lambda_aws_lambda_function_secret_alert, sns_aws_sns_topic_alarms, "Uses", "SNS API: Publish")
  Rel(lambda_aws_lambda_function_write_metrics, athena_aws_athena_workgroup_this, "Uses", "Athena API: StopQueryExecution +5")
  Rel(lambda_aws_lambda_function_write_metrics, glue_aws_glue_catalog_database_this, "Uses", "Glue Data Catalog API: UpdateTable +12")
  Rel(lambda_aws_lambda_function_write_metrics, logging_aws_s3_bucket_audit_logs, "Uses", "S3 API: ListBucket +1")
  Rel(lambda_aws_lambda_function_write_metrics, s3_aws_s3_bucket_write_metrics, "Uses", "S3 API: ListBucketMultipartUploads +2")
  UpdateLayoutConfig($c4ShapeInRow="2", $c4BoundaryInRow="1")
```

| Element | C4 type | Meaning |
|---|---|---|
| `System_Ext` | External system | Outside this boundary; not deployed by this repository |
| `Container` | Container | A separately running unit: a task container or a function |
| `ContainerDb` | Container (data) | A data store |
| `Boundary` | Boundary | Dashed outline grouping what is inside it |
| `Rel` | Relationship | Arrow labelled intent [technology] |

## Deployment

```mermaid
C4Deployment
  title Deployment: SPARC (ECS Fargate, us-east-1)
  Deployment_Node(region, "us-east-1", "AWS Region") {
    Deployment_Node(vpc, "example-vpc", "10.0.0.0/16") {
      Deployment_Node(public, "Public subnets (2)", "10.0.1.0/24, 10.0.2.0/24") {
        Container(alb, "Application Load Balancer", "AWS ALB + WAFv2")
        Container(nat0, "NAT gateway", "AWS NAT gateway", "Private-subnet egress")
      }
      Deployment_Node(private, "Private subnets (2)", "10.0.10.0/24, 10.0.11.0/24") {
        Deployment_Node(ecs, "ECS service example", "FARGATE, desired 1") {
          Container(d_task_eni, "Task network interface", "awsvpc ENI", "example-ecs-sg")
          Container(d_task_sparc_prod_nginx, "example-nginx", "example-nginx", ":8080")
          Container(d_task_sparc_prod, "example", "example", ":3000")
          Container(d_task_sparc_prod_heimdall, "example-heimdall", "heimdall2", ":3001")
        }
        Deployment_Node(n_asg_sparc_prod_cis_rhel9_runner, "ASG example-cis-rhel9-runner", "t4g.small, 0 to 1") {
          Container(asg_sparc_prod_cis_rhel9_runner, "Instance", "EC2 t4g.small")
        }
        Deployment_Node(n_asg_sparc_prod_db_scanner_runner, "ASG example-db-scanner-runner", "t4g.small, 0 to 1") {
          Container(asg_sparc_prod_db_scanner_runner, "Instance", "EC2 t4g.small")
        }
        Container(d_lambda_aws_lambda_function_admin_rotation, "example-admin-rotation", "Lambda, python3.12", "VPC-attached")
        ContainerDb(d_rds_aws_db_instance_main, "example-db", "RDS postgres 15.17, db.t3.micro, single-AZ")
      }
    }
    Deployment_Node(managed, "Regional services, outside the VPC", "AWS-managed") {
      Container(d_lambda_aws_lambda_function_hibernate_watchdog, "example-hibernate-watchdog", "Lambda, python3.12")
      Container(d_lambda_aws_lambda_function_image_pin_guard, "example-image-pin-guard", "Lambda, python3.12")
      Container(d_lambda_aws_lambda_function_secret_alert, "example-secret-alert", "Lambda, python3.12")
      Container(d_lambda_aws_lambda_function_ses_forwarder, "example-ses-forwarder", "Lambda, python3.12")
      Container(d_lambda_aws_lambda_function_write_metrics, "example-write-metrics", "Lambda, python3.12")
      ContainerDb(d_logging_aws_s3_bucket_artifacts, "your-security-artifacts-bucket", "S3")
      ContainerDb(d_logging_aws_s3_bucket_audit_logs, "example-audit-logs", "S3")
      ContainerDb(d_s3_aws_s3_bucket_uploads, "example-uploads", "S3")
      ContainerDb(d_s3_aws_s3_bucket_write_metrics, "example-write-metrics-data-[account]-us-east-1", "S3")
      ContainerDb(d_ses_email_aws_s3_bucket_inbound, "example-ses-inbound", "S3")
    }
  }
  Rel(asg_sparc_prod_db_scanner_runner, d_rds_aws_db_instance_main, "Connects to", "PostgreSQL:5432")
  Rel(alb, d_task_sparc_prod_nginx, "Connects to", "HTTP:8080")
  Rel(d_task_eni, d_rds_aws_db_instance_main, "Connects to", "PostgreSQL:5432")
  UpdateLayoutConfig($c4ShapeInRow="2", $c4BoundaryInRow="1")
```

| Element | C4 type | Meaning |
|---|---|---|
| `Container` | Container | A separately running unit: a task container or a function |
| `ContainerDb` | Container (data) | A data store |
| `Deployment_Node` | Deployment node | Infrastructure a container runs on: region, network, cluster, host group |
| `Rel` | Relationship | Arrow labelled intent [technology] |

## Components: example-admin-rotation (C4 Level 3)

```mermaid
C4Component
  title Components: example-admin-rotation
  Container_Boundary(fn, "example-admin-rotation (AWS/ECS/modules/lambda/scripts/admin_rotation.py)") {
    Component(c_handler, "handler", "Python function", "Entry point")
    Component(c__create_secret, "_create_secret", "Python function")
    Component(c__ensure_rotation_enabled, "_ensure_rotation_enabled", "Python function")
    Component(c__fetch_bearer_token, "_fetch_bearer_token", "Python function")
    Component(c__finish_secret, "_finish_secret", "Python function")
    Component(c__generate_password, "_generate_password", "Python function")
    Component(c__has_pending, "_has_pending", "Python function")
    Component(c__post_refresh, "_post_refresh", "Python function")
    Component(c__publish_failure, "_publish_failure", "Python function")
    Component(c__set_secret, "_set_secret", "Python function")
    Component(c__test_secret, "_test_secret", "Python function")
  }
  System_Ext(svc_secretsmanager, "AWS Secrets Manager", "boto3 secretsmanager")
  System_Ext(svc_sns, "Amazon SNS", "boto3 sns")
  System_Ext(http_env, "HTTPS endpoint from configuration", "URL supplied at runtime, not named in source")
  Rel(c__create_secret, c__generate_password, "Calls", "in-process")
  Rel(c__create_secret, c__has_pending, "Calls", "in-process")
  Rel(c__fetch_bearer_token, svc_secretsmanager, "Uses", "boto3 secretsmanager")
  Rel(c__post_refresh, c__fetch_bearer_token, "Calls", "in-process")
  Rel(c__post_refresh, http_env, "Calls", "HTTPS, urllib")
  Rel(c__publish_failure, svc_sns, "Uses", "boto3 sns")
  Rel(c__set_secret, c__post_refresh, "Calls", "in-process")
  Rel(c__test_secret, c__post_refresh, "Calls", "in-process")
  Rel(c_handler, c__create_secret, "Calls", "in-process")
  Rel(c_handler, c__ensure_rotation_enabled, "Calls", "in-process")
  Rel(c_handler, c__finish_secret, "Calls", "in-process")
  Rel(c_handler, c__publish_failure, "Calls", "in-process")
  Rel(c_handler, c__set_secret, "Calls", "in-process")
  Rel(c_handler, c__test_secret, "Calls", "in-process")
  Rel(c_handler, svc_secretsmanager, "Uses", "boto3 secretsmanager")
  UpdateLayoutConfig($c4ShapeInRow="2", $c4BoundaryInRow="1")
```

| Element | C4 type | Meaning |
|---|---|---|
| `System_Ext` | External system | Outside this boundary; not deployed by this repository |
| `Component` | Component | A unit inside one container: here, a function or a configuration block |
| `Boundary` | Boundary | Dashed outline grouping what is inside it |
| `Rel` | Relationship | Arrow labelled intent [technology] |

## Components: example-hibernate-watchdog (C4 Level 3)

```mermaid
C4Component
  title Components: example-hibernate-watchdog
  Container_Boundary(fn, "example-hibernate-watchdog (AWS/ECS/modules/lambda/scripts/hibernate_watchdog.py)") {
    Component(c_handler, "handler", "Python function", "Entry point")
    Component(c__actual_state, "_actual_state", "Python function")
    Component(c__app_installation_token, "_app_installation_token", "Python function")
    Component(c__b64url, "_b64url", "Python function")
    Component(c__der_read_tlv, "_der_read_tlv", "Python function")
    Component(c__desired_state, "_desired_state", "Python function")
    Component(c__dispatch, "_dispatch", "Python function")
    Component(c__emit_drift_metric, "_emit_drift_metric", "Python function")
    Component(c__make_app_jwt, "_make_app_jwt", "Python function")
    Component(c__rs256_sign, "_rs256_sign", "Python function")
    Component(c__rsa_n_d_from_pem, "_rsa_n_d_from_pem", "Python function")
    Component(c__run_in_progress, "_run_in_progress", "Python function")
  }
  System_Ext(svc_cloudwatch, "Amazon CloudWatch", "boto3 cloudwatch")
  System_Ext(svc_ecs, "Amazon ECS", "boto3 ecs")
  System_Ext(svc_secretsmanager, "AWS Secrets Manager", "boto3 secretsmanager")
  System_Ext(host_api_github_com, "api.github.com", "HTTPS endpoint named in source")
  Rel(c__actual_state, svc_ecs, "Uses", "boto3 ecs")
  Rel(c__app_installation_token, c__make_app_jwt, "Calls", "in-process")
  Rel(c__app_installation_token, svc_secretsmanager, "Uses", "boto3 secretsmanager")
  Rel(c__app_installation_token, host_api_github_com, "Calls", "HTTPS, urllib")
  Rel(c__dispatch, host_api_github_com, "Calls", "HTTPS, urllib")
  Rel(c__emit_drift_metric, svc_cloudwatch, "Uses", "boto3 cloudwatch")
  Rel(c__make_app_jwt, c__b64url, "Calls", "in-process")
  Rel(c__make_app_jwt, c__rs256_sign, "Calls", "in-process")
  Rel(c__make_app_jwt, c__rsa_n_d_from_pem, "Calls", "in-process")
  Rel(c__rsa_n_d_from_pem, c__der_read_tlv, "Calls", "in-process")
  Rel(c__run_in_progress, host_api_github_com, "Calls", "HTTPS, urllib")
  Rel(c_handler, c__actual_state, "Calls", "in-process")
  Rel(c_handler, c__app_installation_token, "Calls", "in-process")
  Rel(c_handler, c__desired_state, "Calls", "in-process")
  Rel(c_handler, c__dispatch, "Calls", "in-process")
  Rel(c_handler, c__emit_drift_metric, "Calls", "in-process")
  Rel(c_handler, c__run_in_progress, "Calls", "in-process")
  UpdateLayoutConfig($c4ShapeInRow="2", $c4BoundaryInRow="1")
```

| Element | C4 type | Meaning |
|---|---|---|
| `System_Ext` | External system | Outside this boundary; not deployed by this repository |
| `Component` | Component | A unit inside one container: here, a function or a configuration block |
| `Boundary` | Boundary | Dashed outline grouping what is inside it |
| `Rel` | Relationship | Arrow labelled intent [technology] |

## Components: example-image-pin-guard (C4 Level 3)

```mermaid
C4Component
  title Components: example-image-pin-guard
  Container_Boundary(fn, "example-image-pin-guard (AWS/ECS/modules/lambda/scripts/image_pin_guard.py)") {
    Component(c_handler, "handler", "Python function", "Entry point")
    Component(c__add_protect_tag, "_add_protect_tag", "Python function")
    Component(c__check_image, "_check_image", "Python function")
    Component(c__config, "_config", "Python function")
    Component(c__describe, "_describe", "Python function")
    Component(c__protected_rank, "_protected_rank", "Python function")
    Component(c__service_images, "_service_images", "Python function")
  }
  System_Ext(svc_cloudwatch, "Amazon CloudWatch", "boto3 cloudwatch")
  System_Ext(svc_ecr, "ecr", "boto3 ecr")
  System_Ext(svc_ecs, "Amazon ECS", "boto3 ecs")
  Rel(c__check_image, c__add_protect_tag, "Calls", "in-process")
  Rel(c__check_image, c__describe, "Calls", "in-process")
  Rel(c__check_image, c__protected_rank, "Calls", "in-process")
  Rel(c_handler, c__check_image, "Calls", "in-process")
  Rel(c_handler, c__config, "Calls", "in-process")
  Rel(c_handler, c__service_images, "Calls", "in-process")
  Rel(c_handler, svc_cloudwatch, "Uses", "boto3 cloudwatch")
  Rel(c_handler, svc_ecr, "Uses", "boto3 ecr")
  Rel(c_handler, svc_ecs, "Uses", "boto3 ecs")
  UpdateLayoutConfig($c4ShapeInRow="2", $c4BoundaryInRow="1")
```

| Element | C4 type | Meaning |
|---|---|---|
| `System_Ext` | External system | Outside this boundary; not deployed by this repository |
| `Component` | Component | A unit inside one container: here, a function or a configuration block |
| `Boundary` | Boundary | Dashed outline grouping what is inside it |
| `Rel` | Relationship | Arrow labelled intent [technology] |

## Components: example-secret-alert (C4 Level 3)

```mermaid
C4Component
  title Components: example-secret-alert
  Container_Boundary(fn, "example-secret-alert (AWS/ECS/modules/lambda/scripts/secret_alert.py)") {
    Component(c_handler, "handler", "Python function", "Entry point")
  }
  System_Ext(svc_sns, "Amazon SNS", "boto3 sns")
  Rel(c_handler, svc_sns, "Uses", "boto3 sns")
  UpdateLayoutConfig($c4ShapeInRow="2", $c4BoundaryInRow="1")
```

| Element | C4 type | Meaning |
|---|---|---|
| `System_Ext` | External system | Outside this boundary; not deployed by this repository |
| `Component` | Component | A unit inside one container: here, a function or a configuration block |
| `Boundary` | Boundary | Dashed outline grouping what is inside it |
| `Rel` | Relationship | Arrow labelled intent [technology] |

## Components: example-ses-forwarder (C4 Level 3)

```mermaid
C4Component
  title Components: example-ses-forwarder
  Container_Boundary(fn, "example-ses-forwarder (AWS/ECS/modules/lambda/scripts/ses_forwarder.py)") {
    Component(c_handler, "handler", "Python function", "Entry point")
  }
  System_Ext(svc_s3, "Amazon S3", "boto3 s3")
  System_Ext(svc_ses, "Amazon SES", "boto3 ses")
  Rel(c_handler, svc_s3, "Uses", "boto3 s3")
  Rel(c_handler, svc_ses, "Uses", "boto3 ses")
  UpdateLayoutConfig($c4ShapeInRow="2", $c4BoundaryInRow="1")
```

| Element | C4 type | Meaning |
|---|---|---|
| `System_Ext` | External system | Outside this boundary; not deployed by this repository |
| `Component` | Component | A unit inside one container: here, a function or a configuration block |
| `Boundary` | Boundary | Dashed outline grouping what is inside it |
| `Rel` | Relationship | Arrow labelled intent [technology] |

## Components: example-write-metrics (C4 Level 3)

```mermaid
C4Component
  title Components: example-write-metrics
  Container_Boundary(fn, "example-write-metrics (AWS/ECS/modules/lambda/scripts/write_metrics_handler.py)") {
    Component(c_handler, "handler", "Python function", "Entry point")
    Component(c__fmt, "_fmt", "Python function")
    Component(c__is_numeric_col, "_is_numeric_col", "Python function")
    Component(c_clear_partition, "clear_partition", "Python function")
    Component(c_do_report, "do_report", "Python function")
    Component(c_do_rollup, "do_rollup", "Python function")
    Component(c_fetch_results, "fetch_results", "Python function")
    Component(c_read_sql, "read_sql", "Python function")
    Component(c_render_table, "render_table", "Python function")
    Component(c_render_trend, "render_trend", "Python function")
    Component(c_run_query, "run_query", "Python function")
  }
  System_Ext(svc_athena, "Amazon Athena", "boto3 athena")
  System_Ext(svc_s3, "Amazon S3", "boto3 s3")
  Rel(c__fmt, c__is_numeric_col, "Calls", "in-process")
  Rel(c_clear_partition, svc_s3, "Uses", "boto3 s3")
  Rel(c_do_report, c_fetch_results, "Calls", "in-process")
  Rel(c_do_report, c_read_sql, "Calls", "in-process")
  Rel(c_do_report, c_render_table, "Calls", "in-process")
  Rel(c_do_report, c_render_trend, "Calls", "in-process")
  Rel(c_do_report, c_run_query, "Calls", "in-process")
  Rel(c_do_report, svc_s3, "Uses", "boto3 s3")
  Rel(c_do_rollup, c_clear_partition, "Calls", "in-process")
  Rel(c_do_rollup, c_read_sql, "Calls", "in-process")
  Rel(c_do_rollup, c_run_query, "Calls", "in-process")
  Rel(c_fetch_results, svc_athena, "Uses", "boto3 athena")
  Rel(c_handler, c_do_report, "Calls", "in-process")
  Rel(c_handler, c_do_rollup, "Calls", "in-process")
  Rel(c_read_sql, svc_s3, "Uses", "boto3 s3")
  Rel(c_render_table, c__fmt, "Calls", "in-process")
  Rel(c_render_table, c__is_numeric_col, "Calls", "in-process")
  Rel(c_run_query, svc_athena, "Uses", "boto3 athena")
  UpdateLayoutConfig($c4ShapeInRow="2", $c4BoundaryInRow="1")
```

| Element | C4 type | Meaning |
|---|---|---|
| `System_Ext` | External system | Outside this boundary; not deployed by this repository |
| `Component` | Component | A unit inside one container: here, a function or a configuration block |
| `Boundary` | Boundary | Dashed outline grouping what is inside it |
| `Rel` | Relationship | Arrow labelled intent [technology] |

## Components: example-heimdall (C4 Level 3, from descriptor)

```mermaid
C4Component
  title Components: example-heimdall (descriptor)
  Container_Boundary(ctr, "example-heimdall (heimdall2:v2.14.0)") {
    Component(c_Web_UI, "Web UI", "Vue SPA, served by the backend", "Views evaluations and results; the viewer for HDF evidence")
    Component(c_API_server, "API server", "NestJS", "REST API: evaluations, users, groups")
    Component(c_Authentication, "Authentication", "Passport strategies", "OIDC and GitHub OAuth configured here; local login is controlled by LOCAL_LOGIN_DISABLED")
    Component(c_HDF_conversion, "HDF conversion", "@mitre/hdf-converters", "Normalises uploaded scanner output into Heimdall Data Format")
    Component(c_Persistence, "Persistence", "Sequelize ORM", "Stores evaluations and users; DATABASE_SSL with the RDS CA bundle")
  }
  Rel(c_Web_UI, c_API_server, "Calls", "HTTPS JSON, same origin")
  Rel(c_API_server, c_Authentication, "Authenticates requests with", "in-process")
  Rel(c_API_server, c_HDF_conversion, "Converts uploads with", "in-process")
  Rel(c_API_server, c_Persistence, "Reads and writes through", "in-process")
  Container(ext_sparc_prod_db, "example-db", "RDS PostgreSQL (heimdall database)")
  Rel(c_Persistence, ext_sparc_prod_db, "Reads and writes", "PostgreSQL:5432")
  UpdateLayoutConfig($c4ShapeInRow="2", $c4BoundaryInRow="1")
```

| Element | C4 type | Meaning |
|---|---|---|
| `Container` | Container | A separately running unit: a task container or a function |
| `Component` | Component | A unit inside one container: here, a function or a configuration block |
| `Boundary` | Boundary | Dashed outline grouping what is inside it |
| `Rel` | Relationship | Arrow labelled intent [technology] |

*Descriptor `docs/c4/components/heimdall.yml` · source: third-party · written against `heimdall2:v2.14.0` · reviewed — by — · next review 2027-03-30.*
> ⚠️ This descriptor is pending maintainer review (no reviewed_by).

## Components: example-nginx (C4 Level 3, from descriptor)

```mermaid
C4Component
  title Components: example-nginx (descriptor)
  Container_Boundary(ctr, "example-nginx (example-nginx:v1.1.3)") {
    Component(c_Health_endpoint, "Health endpoint", "location /nginx-health", "Returns 200 from nginx itself, not proxied (why the ALB health check does not see Rails, #714)")
    Component(c_Rails_server_block, "Rails server block", "server_name _, location /", "Default host: proxies to upstream rails, forwards X-Forwarded-* and the mTLS client-cert headers")
    Component(c_Heimdall_server_block, "Heimdall server block", "server_name ${NGINX_HOST}, location /", "Ships disabled; the task command envsubsts NGINX_HOST into it at start. Proxies with WebSocket upgrade")
    Component(c_Dotfile_deny, "Dotfile deny", "location ~ /\.", "Denies any path segment starting with a dot")
  }
  Container(ext_sparc_prod, "example", "Rails / Puma")
  Rel(c_Rails_server_block, ext_sparc_prod, "Proxies to", "HTTP:3000 localhost")
  Container(ext_sparc_prod_heimdall, "example-heimdall", "Heimdall (Node.js)")
  Rel(c_Heimdall_server_block, ext_sparc_prod_heimdall, "Proxies to", "HTTP:3001 localhost, Host: NGINX_HOST")
  UpdateLayoutConfig($c4ShapeInRow="2", $c4BoundaryInRow="1")
```

| Element | C4 type | Meaning |
|---|---|---|
| `Container` | Container | A separately running unit: a task container or a function |
| `Component` | Component | A unit inside one container: here, a function or a configuration block |
| `Boundary` | Boundary | Dashed outline grouping what is inside it |
| `Rel` | Relationship | Arrow labelled intent [technology] |

*Descriptor `docs/c4/components/nginx.yml` · source: vendored · written against `example-nginx:v1.1.3` · reviewed — by — · next review 2027-03-30.*
> ⚠️ This descriptor is pending maintainer review (no reviewed_by).

## Not decomposed (C4 Level 3)

Containers with no component view, and why. Listed rather than silently absent.

| Container | Kind | Why no component view |
|---|---|---|
| `example` | Rails application | source is in `risk-sentinel/sparc`; its component model is requested in risk-sentinel/sparc#1206 |

## Data & Secrets Access (supplementary, not a C4 level)

```mermaid
graph LR
    ecs_fargate_aws_ecs_cluster_main["ECS Task Role"]

    grp_secrets_manager["Secrets Manager (11)"]
    ecs_fargate_aws_ecs_cluster_main -->|GetSecretValue| grp_secrets_manager
    grp_s3_buckets["S3 Buckets (5)"]
    ecs_fargate_aws_ecs_cluster_main -->|PutObject +2| grp_s3_buckets
    grp_ecr_repos["ECR Repos (7)"]
    ecs_fargate_aws_ecs_cluster_main -->|UploadLayerPart +7| grp_ecr_repos

    style ecs_fargate_aws_ecs_cluster_main fill:#1f3a5f,stroke:#58a6ff,color:#c9d1d9
```

## Security Architecture (supplementary, not a C4 level)

```mermaid
graph LR
    subgraph Network["Network Security"]
        cis_rhel9_runner_aws_security_group_rhel9["SG: example-cis-rhel9-runner-20260605202814425500000001"]
        db_scanner_runner_aws_security_group_runner["SG: example-db-scanner-runner-20260428180704486200000002"]
        networking_aws_security_group_alb["SG: example-alb-sg<br/>IN: 80 from 0.0.0.0/0<br/>IN: 443 from 0.0.0.0/0"]
        networking_aws_security_group_ecs["SG: example-ecs-sg<br/>IN: 8080 from SG"]
        networking_aws_security_group_rds["SG: example-rds-sg<br/>IN: 5432 from SG<br/>IN: 5432 from SG"]
    end
    networking_aws_security_group_rds -->|:5432 tcp| db_scanner_runner_aws_security_group_runner
    networking_aws_security_group_alb -->|:8080 tcp| networking_aws_security_group_ecs
    networking_aws_security_group_ecs -->|:5432 tcp| networking_aws_security_group_rds

    subgraph Secrets["Secrets Management"]
        db_scanner_runner_aws_secretsmanager_secret_runner_app_key["Secret example-sparc-validate-runner-app-key"]
        rds_aws_secretsmanager_secret_db["Secret example/db-credentials"]
        secrets_aws_secretsmanager_secret_admin["Secret example/admin-credentials"]
        secrets_aws_secretsmanager_secret_app["Secret example/app-secrets"]
        secrets_aws_secretsmanager_secret_export_signing_key["Secret example/SPARC_EXPORT_SIGNING_KEY"]
        secrets_aws_secretsmanager_secret_export_signing_key_next["Secret example/SPARC_EXPORT_SIGNING_KEY_NEXT"]
    end

    subgraph Monitoring["Monitoring"]
        cloudwatch_aws_cloudwatch_dashboard_main["Dashboard"]
        cloudwatch_aws_cloudwatch_metric_alarm_alb_5xx["Alarm example-alb-5xx"]
        cloudwatch_aws_cloudwatch_metric_alarm_alb_latency["Alarm example-alb-latency-high"]
        cloudwatch_aws_cloudwatch_metric_alarm_alb_unhealthy["Alarm example-alb-unhealthy-targets"]
        cloudwatch_aws_cloudwatch_metric_alarm_app_secret_access["Alarm example-app-secret-accessed"]
        cloudwatch_aws_cloudwatch_metric_alarm_app_secret_modify["Alarm example-app-secret-modified"]
    end

    style Network fill:#2d333b,stroke:#58a6ff,color:#c9d1d9
    style Secrets fill:#2d333b,stroke:#f0883e,color:#c9d1d9
    style Monitoring fill:#2d333b,stroke:#a371f7,color:#c9d1d9
```

## Observability (supplementary, not a C4 level)

```mermaid
graph LR
    obs_alarms["CloudWatch (18 alarms)"]
    obs_dash["CloudWatch Dashboard"]
    obs_flow["VPC Flow Logs"]
    guardduty_aws_sns_topic_findings["SNS example-guardduty-findings"]
    sns_aws_sns_topic_alarms["SNS example-alarms"]
    obs_alarms -->|Notify| guardduty_aws_sns_topic_findings
    obs_alarms -->|Notify| sns_aws_sns_topic_alarms
```

## Boundary Reference (FedRAMP SC-7)

| Source → Dest | Port | Protocol | TLS | Source SG → Dest SG | ARN Template | IAM Action |
| --- | --- | --- | --- | --- | --- | --- |
| ECS Task → ECR heimdall2 | — | — | — | — | arn:aws:ecr:<region>:<account>:repository/heimdall2 | UploadLayerPart +7 |
| ECS Task → ECR sparc-auditor | — | — | — | — | arn:aws:ecr:<region>:<account>:repository/sparc-auditor | UploadLayerPart +7 |
| ECS Task → ECR sparc-ci-runner | — | — | — | — | arn:aws:ecr:<region>:<account>:repository/sparc-ci-runner | UploadLayerPart +7 |
| ECS Task → ECR sparc-horizon | — | — | — | — | arn:aws:ecr:<region>:<account>:repository/sparc-horizon | UploadLayerPart +7 |
| ECS Task → ECR example | — | — | — | — | arn:aws:ecr:<region>:<account>:repository/example | GetDownloadUrlForLayer +2 |
| ECS Task → ECR example-nginx | — | — | — | — | arn:aws:ecr:<region>:<account>:repository/example-nginx | UploadLayerPart +7 |
| ECS Task → ECR vulcan | — | — | — | — | arn:aws:ecr:<region>:<account>:repository/vulcan | UploadLayerPart +7 |
| ECS Task → S3 example-audit-logs | — | — | — | — | arn:aws:s3:::example-audit-logs | GetBucketAcl |
| ECS Task → S3 your-security-artifacts-bucket | — | — | — | — | arn:aws:s3:::your-security-artifacts-bucket | PutObject +2 |
| ECS Task → S3 example-ses-inbound | — | — | — | — | arn:aws:s3:::example-ses-inbound | GetBucketPublicAccessBlock |
| ECS Task → S3 example-uploads | — | — | — | — | arn:aws:s3:::example-uploads | ListBucket |
| ECS Task → S3 example-write-metrics-data-123456789012-us-east-1 | — | — | — | — | arn:aws:s3:::example-write-metrics-data-123456789012-us-east-1 | ListBucketMultipartUploads +2 |
| ECS Task → Secret example-sparc-validate-runner-app-key | — | — | — | — | arn:aws:secretsmanager:<region>:<account>:secret:example-sparc-validate-runner-app-key-* | GetSecretValue |
| ECS Task → Secret example/SPARC_EXPORT_SIGNING_KEY | — | — | — | — | arn:aws:secretsmanager:<region>:<account>:secret:example/SPARC_EXPORT_SIGNING_KEY-EXAMPLE0002 | ListSecrets |
| ECS Task → Secret example/SPARC_EXPORT_SIGNING_KEY_NEXT | — | — | — | — | arn:aws:secretsmanager:<region>:<account>:secret:example/SPARC_EXPORT_SIGNING_KEY_NEXT-EXAMPLE0003 | ListSecrets |
| ECS Task → Secret example/SPARC_HASH | — | — | — | — | arn:aws:secretsmanager:<region>:<account>:secret:example/SPARC_HASH-EXAMPLE0004 | GetSecretValue |
| ECS Task → Secret example/admin-credentials | — | — | — | — | arn:aws:secretsmanager:<region>:<account>:secret:example/admin-credentials-EXAMPLE0005 | UpdateSecretVersionStage +3 |
| ECS Task → Secret example/app-secrets | — | — | — | — | arn:aws:secretsmanager:<region>:<account>:secret:example/app-secrets-EXAMPLE0007 | GetSecretValue |
| ECS Task → Secret example/db-credentials | — | — | — | — | arn:aws:secretsmanager:<region>:<account>:secret:example/db-credentials-EXAMPLE0009 | GetSecretValue |
| ECS Task → Secret example/heimdall-credentials | — | — | — | — | arn:aws:secretsmanager:<region>:<account>:secret:example/heimdall-credentials-EXAMPLE0010 | GetSecretValue |
| ECS Task → Secret example/hibernate-watchdog-gh-app | — | — | — | — | arn:aws:secretsmanager:<region>:<account>:secret:example/hibernate-watchdog-gh-app-EXAMPLE0011 | GetSecretValue |
| ECS Task → Secret example/rotation-lambda-token | — | — | — | — | arn:aws:secretsmanager:<region>:<account>:secret:example/rotation-lambda-token-EXAMPLE0012 | GetSecretValue |
| ECS Task → Secret example/smtp-credentials | — | — | — | — | arn:aws:secretsmanager:<region>:<account>:secret:example/smtp-credentials-EXAMPLE0013 | GetSecretValue |
| Internet → ALB | 443 | HTTPS | TLS1.2+ | 0.0.0.0/0 → ALB SG | — | — |
| example-alb-sg → example-ecs-sg | 8080 | tcp | — | SG: example-alb-sg → SG: example-ecs-sg | — | — |
| example-ecs-sg → example-rds-sg | 5432 | tcp | — | SG: example-ecs-sg → SG: example-rds-sg | — | — |
| example-rds-sg → example-db-scanner-runner | 5432 | tcp | — | SG: example-rds-sg → SG: example-db-scanner-runner-20260428180704486200000002 | — | — |

## Module Dependency Graph (supplementary, not a C4 level)

```mermaid
graph TD
    acm["acm<br/>(3 resources)"]
    alb["alb<br/>(8 resources)"]
    athena["athena<br/>(23 resources)"]
    aws_config["aws_config<br/>(13 resources)"]
    cis_rhel9_runner["cis_rhel9_runner<br/>(9 resources)"]
    cloudwatch["cloudwatch<br/>(28 resources)"]
    db_scanner_runner["db_scanner_runner<br/>(12 resources)"]
    ecr["ecr<br/>(17 resources)"]
    ecs_fargate["ecs_fargate<br/>(5 resources)"]
    glue["glue<br/>(6 resources)"]
    guardduty["guardduty<br/>(8 resources)"]
    heimdall["heimdall<br/>(5 resources)"]
    iam["iam<br/>(333 resources)"]
    kms["kms<br/>(8 resources)"]
    lambda["lambda<br/>(41 resources)"]
    logging["logging<br/>(17 resources)"]
    networking["networking<br/>(20 resources)"]
    rds["rds<br/>(14 resources)"]
    redirect["redirect<br/>(6 resources)"]
    route53["route53<br/>(1 resources)"]
    s3["s3<br/>(15 resources)"]
    secrets["secrets<br/>(19 resources)"]
    ses_email["ses_email<br/>(24 resources)"]
    sns["sns<br/>(4 resources)"]

    acm --> alb
    kms --> alb
    logging --> alb
    networking --> alb
    kms --> athena
    lambda --> athena
    logging --> athena
    rds --> athena
    s3 --> athena
    iam --> aws_config
    logging --> aws_config
    iam --> cis_rhel9_runner
    kms --> cis_rhel9_runner
    logging --> cis_rhel9_runner
    networking --> cis_rhel9_runner
    rds --> cis_rhel9_runner
    ecs_fargate --> cloudwatch
    iam --> cloudwatch
    kms --> cloudwatch
    lambda --> cloudwatch
    logging --> cloudwatch
    networking --> cloudwatch
    rds --> cloudwatch
    sns --> cloudwatch
    iam --> db_scanner_runner
    kms --> db_scanner_runner
    logging --> db_scanner_runner
    networking --> db_scanner_runner
    rds --> db_scanner_runner
    sns --> db_scanner_runner
    ecs_fargate --> ecr
    logging --> ecr
    alb --> ecs_fargate
    ecr --> ecs_fargate
    iam --> ecs_fargate
    kms --> ecs_fargate
    networking --> ecs_fargate
    rds --> ecs_fargate
    lambda --> glue
    logging --> glue
    rds --> glue
    kms --> guardduty
    logging --> guardduty
    alb --> heimdall
    athena --> iam
    cis_rhel9_runner --> iam
    cloudwatch --> iam
    db_scanner_runner --> iam
    ecr --> iam
    ecs_fargate --> iam
    glue --> iam
    kms --> iam
    lambda --> iam
    logging --> iam
    rds --> iam
    s3 --> iam
    secrets --> iam
    sns --> iam
    logging --> kms
    rds --> kms
    ecs_fargate --> lambda
    iam --> lambda
    kms --> lambda
    logging --> lambda
    networking --> lambda
    rds --> lambda
    s3 --> lambda
    secrets --> lambda
    ses_email --> lambda
    sns --> lambda
    rds --> logging
    s3 --> logging
    db_scanner_runner --> networking
    logging --> networking
    rds --> networking
    networking --> rds
    alb --> redirect
    kms --> s3
    logging --> s3
    rds --> s3
    kms --> secrets
    lambda --> ses_email
    logging --> ses_email
    rds --> ses_email
    kms --> sns
    logging --> sns

    style acm fill:#2d333b,stroke:#f0883e,color:#c9d1d9
    style alb fill:#4a3a1a,stroke:#f0883e,color:#c9d1d9
    style athena fill:#1f3a5f,stroke:#58a6ff,color:#c9d1d9
    style aws_config fill:#1f3a5f,stroke:#58a6ff,color:#c9d1d9
    style cis_rhel9_runner fill:#1f3a5f,stroke:#58a6ff,color:#c9d1d9
    style cloudwatch fill:#2d333b,stroke:#a371f7,color:#c9d1d9
    style db_scanner_runner fill:#1f3a5f,stroke:#58a6ff,color:#c9d1d9
    style ecr fill:#1f3a5f,stroke:#58a6ff,color:#c9d1d9
    style ecs_fargate fill:#1f3a5f,stroke:#58a6ff,color:#c9d1d9
    style glue fill:#1f3a5f,stroke:#58a6ff,color:#c9d1d9
    style guardduty fill:#1f3a5f,stroke:#58a6ff,color:#c9d1d9
    style heimdall fill:#1f3a5f,stroke:#58a6ff,color:#c9d1d9
    style iam fill:#2d333b,stroke:#f0883e,color:#c9d1d9
    style kms fill:#2d333b,stroke:#f0883e,color:#c9d1d9
    style lambda fill:#1f3a5f,stroke:#58a6ff,color:#c9d1d9
    style logging fill:#2d333b,stroke:#a371f7,color:#c9d1d9
    style networking fill:#2d4a1a,stroke:#3fb950,color:#c9d1d9
    style rds fill:#4a1a1a,stroke:#f85149,color:#c9d1d9
    style redirect fill:#1f3a5f,stroke:#58a6ff,color:#c9d1d9
    style route53 fill:#2d333b,stroke:#3fb950,color:#c9d1d9
    style s3 fill:#4a1a1a,stroke:#f85149,color:#c9d1d9
    style secrets fill:#2d333b,stroke:#f0883e,color:#c9d1d9
    style ses_email fill:#1f3a5f,stroke:#58a6ff,color:#c9d1d9
    style sns fill:#2d333b,stroke:#a371f7,color:#c9d1d9
```

---
*Auto-generated from Terraform state on 2026-12-04T18:47:47Z. 639 resources, 359 connections detected. Do not edit manually.*
