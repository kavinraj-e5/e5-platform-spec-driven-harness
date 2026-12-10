"""The store and pipeline contracts: replace is per (repo, surface), a failure keeps the last
good facts, an unchanged commit is skipped, and ids do not depend on line numbers."""
import pytest
from harness import pipeline, repo as R
from harness.model import Node, Edge, nid
from harness.store import Store


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "g.db")


def test_id_is_stable_when_code_moves():
    assert Node("Method", "r", "A#m", line=10).id == Node("Method", "r", "A#m", line=99).id == nid("Method", "r", "A#m")
    with pytest.raises(ValueError):
        Node("Nonsense", "r", "x")


def test_replace_touches_only_its_repo_and_surface(store):
    store.replace("a", "calls", [Node("Method", "a", "A#m")], [], "c1")
    store.replace("a", "rpc", [], [Edge("CALLS_RPC", "Method:a:A#m", "Rpc::S.M", "a", line=3)], "c1")
    store.replace("b", "calls", [Node("Method", "b", "B#m")], [], "c9")
    store.replace("a", "calls", [Node("Method", "a", "A#n")], [], "c2")
    assert {n["id"] for n in store.nodes(kind="Method")} == {"Method:a:A#n", "Method:b:B#m"}
    assert len(store.out("Method:a:A#m", "CALLS_RPC")) == 1          # the rpc surface was not touched


def test_failure_keeps_last_good_facts_and_other_repos_run(store, monkeypatch):
    monkeypatch.setattr(R, "commit", lambda r: {"a": "c1", "b": "c1"}[r])
    monkeypatch.setattr(R, "component_of", lambda r, p: r)
    state = {"boom": False}

    def s(repo):
        if state["boom"] and repo == "a":
            raise RuntimeError("parser died")
        return [Node("Method", repo, "X#m")], []
    monkeypatch.setattr(pipeline, "SURFACES", {"calls": s})
    assert pipeline.run(store, ["a", "b"], log=lambda *a: None)["ok"] == 2
    assert pipeline.run(store, ["a", "b"], log=lambda *a: None)["skipped"] == 2      # commit unchanged
    state["boom"] = True
    out = pipeline.run(store, ["a", "b"], force=True, log=lambda *a: None)
    assert out["ok"] == 1 and out["failed"][0][:2] == ("a", "calls")
    assert store.node("Method:a:X#m") is not None                                    # old facts kept
    assert [r["status"] for r in store.runs() if r["repo"] == "a"] == ["failed"]
    assert not store.done("a", "calls", "c1")                                        # so it is retried


def test_secret_shaped_text_never_reaches_the_graph():
    from harness.store import Store
    s = Store.redact('token: ghp_' + 'a' * 36 + ' url https://bob:hunter2@github.com/x key AKIA' + 'A' * 16)
    assert "ghp_" not in s and "hunter2" not in s and "AKIA" not in s and s.count("<REDACTED>") == 3
    assert Store.redact("https://github.com/x a:b plain") == "https://github.com/x a:b plain"
