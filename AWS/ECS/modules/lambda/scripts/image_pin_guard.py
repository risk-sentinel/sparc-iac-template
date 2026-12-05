"""Image pin guard (#834).

Keeps the images an ECS service runs from being expired by ECR lifecycle
rules, and reports when one is missing or unprotected.

It runs when an ECS deployment of a watched service completes (EventBridge,
#840) and weekly as a backstop (EventBridge Scheduler). It ignores the event
body: every run re-reads the current state, so any trigger does the same work.

Each run, for every service in ECS_SERVICES:
  1. reads the service's current task definition (this works while the service
     is scaled to zero, e.g. hibernated);
  2. resolves each container image in this account's private ECR to a digest
     (a pinned ``@sha256:`` reference, or a tag lookup);
  3. if the digest has no tag starting with PROTECT_TAG_PREFIX, adds one,
     ``<prefix><UTC timestamp>-<short digest>``, by putting the image's exact
     manifest back under the new tag;
  4. checks that the digest ranks within the newest PROTECT_RETAIN_COUNT
     protected images of its repository. That is the window the ECR lifecycle
     policy keeps.

The ECR lifecycle policy gives ``<prefix>*`` a top-priority keep-N rule. A
higher-priority rule claims the images it matches, so no lower rule (a
prerelease age rule, a keep-N version rule, a total-count backstop) can
expire a protected image.

The run publishes one undimensioned metric, ``UnprotectedPinnedImages``, with
the number of images that are missing or outside the protected window. An
alarm on it notifies once when it breaches and once when it recovers; the log
names each image. Images from other registries (Docker Hub, another account
or region) are logged and skipped: their retention is not ours to manage.

Environment:
  ECS_CLUSTER            cluster name
  ECS_SERVICES           comma-separated service names
  PROTECT_TAG_PREFIX     e.g. ``deployed-prod-``
  PROTECT_RETAIN_COUNT   must equal the lifecycle rule's countNumber
  METRIC_NAMESPACE       CloudWatch namespace for the metric
"""

import hashlib
import os
import re
from datetime import datetime, timezone

import boto3
from botocore.exceptions import ClientError

ECR_IMAGE_RE = re.compile(
    r"^(?P<account>\d{12})\.dkr\.ecr\.(?P<region>[a-z0-9-]+)\.amazonaws\.com/"
    r"(?P<repo>[^@:]+)(?::(?P<tag>[^@]+))?(?:@(?P<digest>sha256:[0-9a-f]{64}))?$"
)

MANIFEST_MEDIA_TYPES = [
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
]

METRIC_NAME = "UnprotectedPinnedImages"


def _config():
    services = [s.strip() for s in os.environ["ECS_SERVICES"].split(",") if s.strip()]
    if not services:
        raise ValueError("ECS_SERVICES is empty")
    return {
        "cluster": os.environ["ECS_CLUSTER"],
        "services": services,
        "prefix": os.environ["PROTECT_TAG_PREFIX"],
        "retain": int(os.environ["PROTECT_RETAIN_COUNT"]),
        "namespace": os.environ["METRIC_NAMESPACE"],
    }


def _service_images(ecs, cluster, services):
    """Return the set of image references the services' current task definitions pin."""
    resp = ecs.describe_services(cluster=cluster, services=services)
    if resp.get("failures"):
        raise RuntimeError(f"describe_services failures: {resp['failures']}")
    images = set()
    for svc in resp["services"]:
        td = ecs.describe_task_definition(taskDefinition=svc["taskDefinition"])
        for c in td["taskDefinition"]["containerDefinitions"]:
            images.add(c["image"])
    return images


def _describe(ecr, account, repo, image_id):
    """describe_images for one image, or None if it does not exist."""
    try:
        resp = ecr.describe_images(registryId=account, repositoryName=repo, imageIds=[image_id])
    except ClientError as e:
        if e.response["Error"]["Code"] == "ImageNotFoundException":
            return None
        raise
    return resp["imageDetails"][0]


def _add_protect_tag(ecr, account, repo, digest, tag):
    """Put the image's exact manifest back under a new tag (same digest)."""
    resp = ecr.batch_get_image(
        registryId=account,
        repositoryName=repo,
        imageIds=[{"imageDigest": digest}],
        acceptedMediaTypes=MANIFEST_MEDIA_TYPES,
    )
    if resp.get("failures") or not resp.get("images"):
        raise RuntimeError(f"batch_get_image {repo}@{digest}: {resp.get('failures')}")
    image = resp["images"][0]
    manifest = image["imageManifest"]
    # The tag must land on THIS digest. A manifest that is not byte-identical
    # would create a new digest instead, so check before putting.
    actual = "sha256:" + hashlib.sha256(manifest.encode("utf-8")).hexdigest()
    if actual != digest:
        raise RuntimeError(f"{repo}: manifest hash {actual} != pinned {digest}; not tagging")
    kwargs = {
        "registryId": account,
        "repositoryName": repo,
        "imageManifest": manifest,
        "imageTag": tag,
        "imageDigest": digest,
    }
    if image.get("imageManifestMediaType"):
        kwargs["imageManifestMediaType"] = image["imageManifestMediaType"]
    ecr.put_image(**kwargs)


def _protected_rank(ecr, account, repo, digest, prefix, just_tagged_at=None):
    """0-based rank of digest among the repo's protected images, newest push first.

    just_tagged_at is the digest's imagePushedAt when this run has just tagged
    it. The describe_images list is eventually consistent and can miss a tag
    added seconds ago, so the digest is counted as protected even if the list
    does not show it yet (#837).
    """
    protected = {}
    paginator = ecr.get_paginator("describe_images")
    for page in paginator.paginate(
        registryId=account, repositoryName=repo, filter={"tagStatus": "TAGGED"}
    ):
        for d in page["imageDetails"]:
            if any(t.startswith(prefix) for t in d.get("imageTags", [])):
                protected[d["imageDigest"]] = d["imagePushedAt"]
    if just_tagged_at is not None:
        protected.setdefault(digest, just_tagged_at)
    ranked = sorted(((pushed, dg) for dg, pushed in protected.items()), reverse=True)
    for rank, (_, dg) in enumerate(ranked):
        if dg == digest:
            return rank
    return None


def _check_image(ecr, region, account_id, ref, cfg, now):
    """Protect one image. Return True if it is protected, False if missing or at risk."""
    m = ECR_IMAGE_RE.match(ref)
    if not m or m["account"] != account_id or m["region"] != region:
        print(f"SKIP {ref}: not in this account's ECR in {region}")
        return True
    repo, digest, tag = m["repo"], m["digest"], m["tag"]
    image_id = {"imageDigest": digest} if digest else {"imageTag": tag or "latest"}

    detail = _describe(ecr, account_id, repo, image_id)
    if detail is None:
        print(f"MISSING {ref}: the image the task definition pins is not in ECR")
        return False
    digest = detail["imageDigest"]

    tags = detail.get("imageTags", [])
    just_tagged_at = None
    if any(t.startswith(cfg["prefix"]) for t in tags):
        print(f"OK {repo}@{digest[:19]} already protected")
    else:
        new_tag = f"{cfg['prefix']}{now:%Y%m%dT%H%M%SZ}-{digest[7:19]}"
        pushed_before = detail["imagePushedAt"]
        _add_protect_tag(ecr, account_id, repo, digest, new_tag)
        after = _describe(ecr, account_id, repo, {"imageDigest": digest})
        print(
            f"TAGGED {repo}@{digest[:19]} as {new_tag} "
            f"(imagePushedAt before={pushed_before.isoformat()} after={after['imagePushedAt'].isoformat()})"
        )
        just_tagged_at = after["imagePushedAt"]

    rank = _protected_rank(ecr, account_id, repo, digest, cfg["prefix"], just_tagged_at)
    if rank is None or rank >= cfg["retain"]:
        print(
            f"AT RISK {repo}@{digest[:19]}: rank {rank} among protected images; "
            f"the lifecycle rule keeps only the newest {cfg['retain']}"
        )
        return False
    return True


def handler(event, context):
    cfg = _config()
    # Account from the function ARN: no sts call (and no grant) needed.
    account_id = context.invoked_function_arn.split(":")[4]
    region = os.environ["AWS_REGION"]
    ecs = boto3.client("ecs")
    ecr = boto3.client("ecr")
    cw = boto3.client("cloudwatch")
    now = datetime.now(timezone.utc)

    images = _service_images(ecs, cfg["cluster"], cfg["services"])
    unprotected = 0
    errors = []
    for ref in sorted(images):
        try:
            if not _check_image(ecr, region, account_id, ref, cfg, now):
                unprotected += 1
        except Exception as e:  # keep checking the other images, then fail the run
            errors.append(f"{ref}: {e}")
            unprotected += 1
            print(f"ERROR {ref}: {e}")

    cw.put_metric_data(
        Namespace=cfg["namespace"],
        MetricData=[{"MetricName": METRIC_NAME, "Value": unprotected, "Unit": "Count"}],
    )
    print(f"{len(images)} image(s) checked, {unprotected} unprotected")
    if errors:
        # Fail the invocation so the Errors alarm fires as well.
        raise RuntimeError("; ".join(errors))
    return {"images": len(images), "unprotected": unprotected}
