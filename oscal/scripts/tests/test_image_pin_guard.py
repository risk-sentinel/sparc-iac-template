"""Tests for the image pin guard Lambda (#834).

Loads the handler from AWS/ECS/modules/lambda/scripts/image_pin_guard.py and
drives it with small in-memory fakes for ECS, ECR and CloudWatch. The fake ECR
keeps manifests as exact strings and enforces what the real service does on
PutImage: the manifest must hash to the given digest, and a tag cannot be
reused (the repositories are IMMUTABLE).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from botocore.exceptions import ClientError

REPO_ROOT = Path(__file__).resolve().parents[3]
HANDLER_SRC = REPO_ROOT / "AWS/ECS/modules/lambda/scripts/image_pin_guard.py"

ACCOUNT = "111122223333"
REGION = "us-east-1"
REGISTRY = f"{ACCOUNT}.dkr.ecr.{REGION}.amazonaws.com"
PREFIX = "deployed-prod-"
INDEX = "application/vnd.oci.image.index.v1+json"
T0 = datetime(2026, 11, 1, tzinfo=timezone.utc)


@pytest.fixture(scope="session")
def guard():
    spec = importlib.util.spec_from_file_location("image_pin_guard", str(HANDLER_SRC))
    module = importlib.util.module_from_spec(spec)
    sys.modules["image_pin_guard"] = module
    spec.loader.exec_module(module)
    return module


def _manifest(seed: str) -> tuple[str, str]:
    body = json.dumps({"schemaVersion": 2, "mediaType": INDEX, "manifests": [], "seed": seed})
    return body, "sha256:" + hashlib.sha256(body.encode()).hexdigest()


class FakeECR:
    def __init__(self, list_lags=False):
        self.images = {}  # (repo, digest) -> {"manifest", "tags", "pushed"}
        self.puts = []
        # Like the real list, which is eventually consistent: hide tags added by
        # put_image from the describe_images paginator.
        self.list_lags = list_lags

    def add(self, repo, seed, tags, pushed=T0):
        body, digest = _manifest(seed)
        self.images[(repo, digest)] = {"manifest": body, "tags": list(tags), "pushed": pushed}
        return digest

    def _find(self, repo, image_id):
        for (r, d), img in self.images.items():
            if r != repo:
                continue
            if image_id.get("imageDigest") == d or image_id.get("imageTag") in img["tags"]:
                return d, img
        raise ClientError({"Error": {"Code": "ImageNotFoundException", "Message": "nope"}}, "DescribeImages")

    def _detail(self, repo, d, img):
        return {"repositoryName": repo, "imageDigest": d, "imageTags": list(img["tags"]), "imagePushedAt": img["pushed"]}

    def describe_images(self, registryId, repositoryName, imageIds):
        d, img = self._find(repositoryName, imageIds[0])
        return {"imageDetails": [self._detail(repositoryName, d, img)]}

    def batch_get_image(self, registryId, repositoryName, imageIds, acceptedMediaTypes):
        d, img = self._find(repositoryName, imageIds[0])
        return {"images": [{"imageManifest": img["manifest"], "imageManifestMediaType": INDEX, "imageId": {"imageDigest": d}}], "failures": []}

    def put_image(self, registryId, repositoryName, imageManifest, imageTag, imageDigest, imageManifestMediaType=None):
        actual = "sha256:" + hashlib.sha256(imageManifest.encode()).hexdigest()
        assert actual == imageDigest, "manifest does not match digest"
        for (r, _), img in self.images.items():
            if r == repositoryName and imageTag in img["tags"]:
                raise ClientError({"Error": {"Code": "ImageTagAlreadyExistsException", "Message": "x"}}, "PutImage")
        self.images[(repositoryName, imageDigest)]["tags"].append(imageTag)
        self.puts.append((repositoryName, imageDigest, imageTag))

    def get_paginator(self, name):
        assert name == "describe_images"
        ecr = self

        class P:
            def paginate(self, registryId, repositoryName, filter):
                hidden = {p[2] for p in ecr.puts} if ecr.list_lags else set()
                details = []
                for (r, d), img in ecr.images.items():
                    tags = [t for t in img["tags"] if t not in hidden]
                    if r == repositoryName and tags:
                        details.append({**ecr._detail(r, d, img), "imageTags": tags})
                yield {"imageDetails": details}

        return P()


class FakeECS:
    def __init__(self, images):
        self.images = images

    def describe_services(self, cluster, services):
        return {"services": [{"serviceName": s, "taskDefinition": "td:1"} for s in services], "failures": []}

    def describe_task_definition(self, taskDefinition):
        return {"taskDefinition": {"containerDefinitions": [{"image": i} for i in self.images]}}


class FakeCW:
    def __init__(self):
        self.values = []

    def put_metric_data(self, Namespace, MetricData):
        assert Namespace == "SPARC/ImagePinGuard"
        self.values.append(MetricData[0]["Value"])


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("ECS_CLUSTER", "c")
    monkeypatch.setenv("ECS_SERVICES", "s")
    monkeypatch.setenv("PROTECT_TAG_PREFIX", PREFIX)
    monkeypatch.setenv("PROTECT_RETAIN_COUNT", "5")
    monkeypatch.setenv("METRIC_NAMESPACE", "SPARC/ImagePinGuard")
    monkeypatch.setenv("AWS_REGION", REGION)


def _run(guard, monkeypatch, ecr, task_images):
    cw = FakeCW()
    clients = {"ecr": ecr, "ecs": FakeECS(task_images), "cloudwatch": cw}
    monkeypatch.setattr(guard.boto3, "client", lambda name: clients[name])
    ctx = SimpleNamespace(invoked_function_arn=f"arn:aws:lambda:{REGION}:{ACCOUNT}:function:g")
    return guard.handler({}, ctx), cw


def test_tags_unprotected_pinned_digest(guard, monkeypatch, env):
    ecr = FakeECR()
    d = ecr.add("example", "rf2", ["v1.18.0-rf.2"])
    result, cw = _run(guard, monkeypatch, ecr, [f"{REGISTRY}/example@{d}"])
    assert len(ecr.puts) == 1
    repo, digest, tag = ecr.puts[0]
    assert (repo, digest) == ("example", d)
    assert tag.startswith(PREFIX) and tag.endswith(d[7:19])
    assert result == {"images": 1, "unprotected": 0}
    assert cw.values == [0]


def test_already_protected_is_not_retagged(guard, monkeypatch, env):
    ecr = FakeECR()
    d = ecr.add("example", "a", ["v1", PREFIX + "20261101T000000Z-x"])
    result, cw = _run(guard, monkeypatch, ecr, [f"{REGISTRY}/example@{d}"])
    assert ecr.puts == []
    assert cw.values == [0]


def test_tag_and_digest_reference_and_tag_only_reference(guard, monkeypatch, env):
    ecr = FakeECR()
    d1 = ecr.add("example", "a", ["v1"])
    ecr.add("example-nginx", "b", ["v1.1.3"])
    _, cw = _run(guard, monkeypatch, ecr, [f"{REGISTRY}/example:v1@{d1}", f"{REGISTRY}/example-nginx:v1.1.3"])
    assert sorted(p[0] for p in ecr.puts) == ["example", "example-nginx"]
    assert cw.values == [0]


def test_missing_image_counts_without_failing(guard, monkeypatch, env):
    ecr = FakeECR()
    _, gone = _manifest("gone")
    result, cw = _run(guard, monkeypatch, ecr, [f"{REGISTRY}/example@{gone}"])
    assert result["unprotected"] == 1
    assert cw.values == [1]


def test_foreign_images_are_skipped(guard, monkeypatch, env):
    ecr = FakeECR()
    refs = [
        "mitre/heimdall2:release-latest",
        f"444455556666.dkr.ecr.{REGION}.amazonaws.com/other:v1",
        f"{ACCOUNT}.dkr.ecr.eu-west-1.amazonaws.com/example:v1",
    ]
    result, cw = _run(guard, monkeypatch, ecr, refs)
    assert ecr.puts == [] and result["unprotected"] == 0 and cw.values == [0]


def test_running_image_outside_protected_window_alerts(guard, monkeypatch, env):
    ecr = FakeECR()
    old = ecr.add("example", "old", ["v1", PREFIX + "old-tag"], pushed=T0)
    for i in range(5):
        ecr.add("example", f"n{i}", [f"v2.{i}", f"{PREFIX}new-{i}"], pushed=T0 + timedelta(days=i + 1))
    result, cw = _run(guard, monkeypatch, ecr, [f"{REGISTRY}/example@{old}"])
    assert result["unprotected"] == 1
    assert cw.values == [1]


def test_just_tagged_image_counts_while_list_lags(guard, monkeypatch, env):
    # #837: the first run after a deploy tags the image, then lists the repo
    # before the list shows the new tag. That is not "at risk".
    ecr = FakeECR(list_lags=True)
    for i in range(4):
        ecr.add("example", f"p{i}", [f"{PREFIX}p-{i}"], pushed=T0 - timedelta(days=i + 1))
    d = ecr.add("example-nginx", "nginx", ["v1.1.3"])
    e = ecr.add("example", "rf2", ["v1.18.0-rf.2"], pushed=T0)
    result, cw = _run(guard, monkeypatch, ecr, [f"{REGISTRY}/example-nginx@{d}", f"{REGISTRY}/example@{e}"])
    assert len(ecr.puts) == 2
    assert result == {"images": 2, "unprotected": 0}
    assert cw.values == [0]


def test_just_tagged_old_image_outside_window_still_alerts(guard, monkeypatch, env):
    # Counting the just-tagged digest must not hide a rollback to an image
    # pushed before the newest N protected ones.
    ecr = FakeECR(list_lags=True)
    old = ecr.add("example", "old", ["v1"], pushed=T0)
    for i in range(5):
        ecr.add("example", f"n{i}", [f"{PREFIX}new-{i}"], pushed=T0 + timedelta(days=i + 1))
    result, cw = _run(guard, monkeypatch, ecr, [f"{REGISTRY}/example@{old}"])
    assert len(ecr.puts) == 1
    assert result["unprotected"] == 1
    assert cw.values == [1]


def test_hash_mismatch_never_tags_and_fails_after_metric(guard, monkeypatch, env):
    ecr = FakeECR()
    d = ecr.add("example", "a", ["v1"])
    ecr.images[("example", d)]["manifest"] += "\n"  # what `--output text` did on 2026-11-13
    with pytest.raises(RuntimeError, match="manifest hash"):
        _run(guard, monkeypatch, ecr, [f"{REGISTRY}/example@{d}"])
    assert ecr.puts == []


def test_one_bad_image_does_not_stop_the_others(guard, monkeypatch, env):
    ecr = FakeECR()
    bad = ecr.add("example", "bad", ["v1"])
    ecr.images[("example", bad)]["manifest"] += " "
    good = ecr.add("example-nginx", "good", ["v1.1.3"])
    cw = FakeCW()
    clients = {"ecr": ecr, "ecs": FakeECS([f"{REGISTRY}/example@{bad}", f"{REGISTRY}/example-nginx@{good}"]), "cloudwatch": cw}
    monkeypatch.setattr(guard.boto3, "client", lambda name: clients[name])
    ctx = SimpleNamespace(invoked_function_arn=f"arn:aws:lambda:{REGION}:{ACCOUNT}:function:g")
    with pytest.raises(RuntimeError):
        guard.handler({}, ctx)
    assert [p[0] for p in ecr.puts] == ["example-nginx"]
    assert cw.values == [1]  # metric published before the run fails


def test_deploy_event_input_does_the_same_work(guard, monkeypatch, env):
    # #840: EventBridge passes the ECS deployment event; the guard ignores it and
    # re-reads the service, so the result matches a scheduled run.
    event = {
        "source": "aws.ecs",
        "detail-type": "ECS Deployment State Change",
        "resources": [f"arn:aws:ecs:{REGION}:{ACCOUNT}:service/c/s"],
        "detail": {"eventName": "SERVICE_DEPLOYMENT_COMPLETED", "deploymentId": "ecs-svc/1"},
    }
    ecr = FakeECR()
    d = ecr.add("example", "rf3", ["v1.18.0-rf.3"])
    cw = FakeCW()
    clients = {"ecr": ecr, "ecs": FakeECS([f"{REGISTRY}/example@{d}"]), "cloudwatch": cw}
    monkeypatch.setattr(guard.boto3, "client", lambda name: clients[name])
    ctx = SimpleNamespace(invoked_function_arn=f"arn:aws:lambda:{REGION}:{ACCOUNT}:function:g")
    assert guard.handler(event, ctx) == {"images": 1, "unprotected": 0}
    assert len(ecr.puts) == 1 and cw.values == [0]


def test_empty_services_rejected(guard, monkeypatch, env):
    monkeypatch.setenv("ECS_SERVICES", " , ")
    with pytest.raises(ValueError):
        guard._config()
