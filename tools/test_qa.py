"""e5 qa: a change set ships only when its suites ran, added no new failure, and the user accepted."""
import json
from pathlib import Path
import qa


def _result(cs: Path, repo: str, kind: str, tests: int, failing: list[str]):
    (cs / "qa").mkdir(parents=True, exist_ok=True)
    (cs / "qa" / f"{repo}.{kind}.json").write_text(json.dumps(
        {"repo": repo, "kind": kind, "ran": True, "tests": tests, "failed": len(failing), "failing": failing}))


def test_reports_are_summed_and_failing_tests_named(tmp_path):
    d = tmp_path / "target/surefire-reports"; d.mkdir(parents=True)
    (d / "TEST-a.xml").write_text('<testsuite><testcase classname="A" name="ok"/>'
                                  '<testcase classname="A" name="bad"><failure/></testcase>'
                                  '<testcase classname="A" name="off"><skipped/></testcase></testsuite>')
    assert qa.summarise(tmp_path) == {"tests": 3, "failed": 1, "skipped": 1, "failing": ["A#bad"]}


def test_only_new_failures_block_and_acceptance_is_required(tmp_path, monkeypatch):
    monkeypatch.setattr(qa.W, "STATE", tmp_path)
    cs = tmp_path / "changesets/cs-1"; cs.mkdir(parents=True)
    assert "no test run is recorded" in qa.status("cs-1")["problems"]
    _result(cs, "interface", "baseline", 10, ["A#old"])
    _result(cs, "interface", "change", 11, ["A#old", "B#new"])
    assert any("1 new failing" in p and "B#new" in p for p in qa.status("cs-1")["problems"])
    _result(cs, "interface", "change", 11, ["A#old"])                       # only the old failure is left
    assert qa.status("cs-1")["problems"] == [
        "qa.md does not say `status: passed` (the user has not accepted the QA result)"]
    (cs / "qa.md").write_text("---\nstatus: passed\n---\n")
    assert qa.status("cs-1")["problems"] == []
    _result(cs, "interface", "change", 9, ["A#old"])                        # tests were deleted or disabled
    assert any("fewer tests" in p for p in qa.status("cs-1")["problems"])
