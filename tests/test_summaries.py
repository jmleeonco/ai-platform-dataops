"""The list pages read small summaries of a run's large files: right values, and never stale."""
import json
import os

import pytest

from dataops import summaries


@pytest.fixture
def run_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(summaries, "SMALL", 0)          # every file counts as large
    monkeypatch.setattr(summaries, "_mem", {})
    d = tmp_path / "runs" / "20261228T000000-00000000"
    (d / "transfers").mkdir(parents=True)
    return d


def _write(path, obj):
    path.write_text(json.dumps(obj), encoding="utf-8")


def test_values_and_missing_files(run_dir):
    assert summaries.plan_head(run_dir) == {} and summaries.manifest_instances(run_dir) is None
    assert summaries.journal_heads(run_dir) == []
    _write(run_dir / "plan.json", {"dataset": {"name": "가"}, "pilot": {"subjects": ["a"]}, "series": [
        {"subject_key": "a", "kind": "ct"}, {"subject_key": "a", "kind": "rtstruct"},
        {"subject_key": "b", "kind": "ct", "excluded": True}]})
    _write(run_dir / "manifest.json", {"instances": [1, 2, 3]})
    _write(run_dir / "transfers" / "central_x.json", {"target_key": "central:x", "sessions": [
        {"started_at": "1", "finished_at": "2"}, {"started_at": "3", "finished_at": "4"}],
        "instances": {"1": {"status": "accepted"}, "2": {"status": "accepted"}, "3": {"status": "failed"}}})
    assert summaries.plan_head(run_dir) == {"dataset": {"name": "가"}, "pilot_subjects": ["a"], "subjects_active": 1}
    assert summaries.plan_size(run_dir) == {"cases": 1, "series": 2}
    assert summaries.manifest_instances(run_dir) == 3
    assert summaries.journal_heads(run_dir) == [{"target_key": "central:x", "scope": "full", "files": 3, "sessions": 2,
                                                 "counts": {"accepted": 2, "failed": 1}, "started_at": "1",
                                                 "finished_at": "4"}]


def test_kept_across_a_restart_and_renewed_when_the_file_changes(run_dir, monkeypatch):
    f = run_dir / "manifest.json"
    _write(f, {"instances": [1]})
    assert summaries.manifest_instances(run_dir) == 1
    reads = []
    real = summaries.read_json
    monkeypatch.setattr(summaries, "read_json", lambda p: reads.append(p) or real(p))
    summaries._mem.clear()                               # a new process
    assert summaries.manifest_instances(run_dir) == 1 and not reads
    _write(f, {"instances": [1, 2]})
    assert summaries.manifest_instances(run_dir) == 2 and len(reads) == 1
    st = f.stat()                                        # same size, other content, later mtime
    _write(f, {"instances": [3, 4]})
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    summaries.manifest_instances(run_dir)
    assert len(reads) == 2


def test_the_caller_cannot_change_the_kept_value(run_dir):
    _write(run_dir / "plan.json", {"dataset": {"name": "x"}})
    summaries.plan_head(run_dir)["dataset"]["name"] = "y"
    assert summaries.plan_head(run_dir)["dataset"]["name"] == "x"
