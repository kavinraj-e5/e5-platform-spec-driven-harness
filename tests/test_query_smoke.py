"""Every tool answers for every component without raising, within the page budget. Needs a built
graph (./e5 sync); skipped without one. This is the test that a keyword clash in one section
of `component` would have failed."""
import json
import pytest
from harness import repo as R

pytestmark = pytest.mark.skipif(not R.DB.is_file(), reason="no graph/platform.db: run the pipeline first")


def test_component_answers_for_every_component():
    from query import kb_nav as n
    for name in R.components():
        r = n.component(name)
        assert r["ok"], (name, r)
        assert len(json.dumps(r, default=str)) < n.BUDGET_CHARS * 2.5, name
        page = r["next_page"]
        while page:
            r = n.component(name, page=page)
            page = r["next_page"]


def test_trace_contract_flow_search_do_not_raise():
    from query import kb_nav as n
    assert n.trace("WorkflowManagerTaskHandler#pollForTask", depth=3)["ok"]
    assert n.trace("NoSuch#method")["ok"] is False
    assert n.contract("DeploymentManagementService.GetDeployment")["ok"]
    assert n.contract("task-manager-inbound")["ok"]
    assert n.impact("DeploymentManagementService.GetDeployment")["ok"]
    assert n.flow("FbWorkerPodScaleAppWorker")["ok"]
    assert n.search("scale down a worker pod")["ok"]


def test_task_edges_join_sender_to_handler():
    """workflow-manager sends fb-pod-scale-down; the fb worker handles it. If the join by
    value breaks, the trace stops at the sender again."""
    from query import kb_nav as n
    r = n.flow("fb-pod-scale-down")
    rel = {(i["relation"], i.get("component")) for i in r["items"]}
    assert ("sends", "workflow-manager") in rel and any(k == "handles" and c != "workflow-manager" for k, c in rel), rel
    assert n._authored("SCALE_APP_WORKER")[2] == [], "an authored hop no longer shows in the code"


def test_freshness_names_every_repo_and_flags_pin_drift():
    from query import kb_nav as n
    r = n.freshness()
    assert r["ok"] and r["total_items"] == len(R.registry())
    for it in r["items"]:
        if it["checkout"] and it["pinned"] and not it["checkout"].startswith(it["pinned"][:7]):
            assert any(g.startswith(f"{it['repo']}: registry pins") for g in r["gaps"]), it
