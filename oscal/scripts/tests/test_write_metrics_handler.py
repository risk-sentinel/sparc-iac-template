"""Tests for the s3-write-metrics report mode (#776).

Loads the handler from AWS/ECS/modules/lambda/scripts/write_metrics_handler.py
with a stub environment. Athena and S3 are replaced by stubs, so nothing here
touches AWS.

The regression under test: the scheduled report shipped with REPORT_QUERIES
unwired, ran zero queries, and wrote a header-only page that looked like a quiet
day. Report mode with nothing to run must now fail instead of writing.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
HANDLER_SRC = REPO_ROOT / "AWS/ECS/modules/lambda/scripts/write_metrics_handler.py"

ENV = {
    "AWS_DEFAULT_REGION": "us-east-1",
    "ATHENA_DATABASE": "db",
    "ATHENA_WORKGROUP": "wg",
    "SQL_BUCKET": "bucket",
    "ROLLUP_BUCKET": "bucket",
    "ROLLUP_PREFIX": "rollup/daily_object_writes/",
    "REPORT_BUCKET": "bucket",
    "BUCKET_OWNER": "000000000000",
}


class _S3Stub:
    def __init__(self):
        self.puts = []

    def put_object(self, **kwargs):
        self.puts.append(kwargs)


def _load(monkeypatch, report_queries):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("REPORT_QUERIES", report_queries)
    spec = importlib.util.spec_from_file_location("write_metrics_handler", str(HANDLER_SRC))
    module = importlib.util.module_from_spec(spec)
    sys.modules["write_metrics_handler"] = module
    spec.loader.exec_module(module)
    module.s3 = _S3Stub()
    module.read_sql = lambda name: f"SELECT 1 -- {name}"
    module.run_query = lambda sql, context=None, label="": f"qid-{label}"
    module.fetch_results = lambda qid, max_rows=1000: (["bucket", "writes"], [["b", "3"]])
    return module


def test_report_with_no_queries_raises_and_writes_nothing(monkeypatch):
    wm = _load(monkeypatch, "")
    with pytest.raises(ValueError, match="no queries to run"):
        wm.handler({"mode": "report"}, None)
    assert wm.s3.puts == [], "an empty report must not overwrite the published page"


def test_report_from_environment_renders_each_query(monkeypatch):
    wm = _load(monkeypatch, "top_prefixes_by_writes,writes_by_principal")
    out = wm.handler({"mode": "report"}, None)
    assert out["queries"] == ["top_prefixes_by_writes", "writes_by_principal"]
    # index.html plus the timestamped history copy
    assert len(wm.s3.puts) == 2
    page = wm.s3.puts[0]["Body"]
    page = page.decode() if isinstance(page, bytes) else page
    assert 'id="top_prefixes_by_writes"' in page
    assert 'id="writes_by_principal"' in page


def test_event_queries_override_an_empty_environment(monkeypatch):
    wm = _load(monkeypatch, "")
    out = wm.handler({"mode": "report", "queries": ["failed_writes"]}, None)
    assert out["queries"] == ["failed_writes"]
    assert len(wm.s3.puts) == 2
