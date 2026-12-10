#!/usr/bin/env python3
"""Search variants compared on requests in plain words (a build-time set; the held-out set has
its own locate questions and is not read here).

    python3 evals/locate_dev.py [lexical|semantic|hybrid ...]

Each request names the component(s) a developer would have to open. Reported per variant:
right component ranked first, within the first three, and the mean reciprocal rank.
"""
from __future__ import annotations
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from harness import repo as R, search as S
from harness.store import Store

# Written from the 2026-12-06 code review, in a requester's words, avoiding the code's own names.
Q = [
    ("stop app worker pods from being killed in the middle of a task when we deploy", {"workflow-manager", "workflow-ops"}),
    ("where is it decided which waiting task is picked first", {"akst", "task-manager"}),
    ("add a new input field to the mutation that starts a workflow", {"interface"}),
    ("customer wants a callback to their own URL when a run finishes", {"webhook-service", "webhook-dispatcher"}),
    ("keep a record of who changed what, for compliance", {"audit-service"}),
    ("how many workers does a function block get when load goes up", {"dynamic-scaling", "task-reader"}),
    ("add a column to the stored deployment version", {"deployment-mgmt"}),
    ("the login is not given back to the pool after the bot finishes", {"workflow-manager"}),
    ("robot framework keywords that every bot worker has", {"rf-fb-worker-core", "fb-worker"}),
    ("the build job that makes a variant image and pushes it to the registry", {"devops-pipeline", "jenkins"}),
    ("per environment settings for one customer's workflow", {"workflow-config"}),
    ("a task that was not finished before its deadline", {"akst", "task-manager"}),
    ("keep data between two steps of a workflow", {"state-service", "platform-core", "wf-engine"}),
    ("business events of a run that reports are built from", {"event-store", "event-processor"}),
    ("library a service uses to publish an event", {"eventstore-client-sdk"}),
    ("read the waiting work and estimate how many workers are needed", {"task-reader", "dynamic-scaling"}),
    ("java library that sends a task through the transport protocol", {"task-sdk-java"}),
    ("python library that sends a task through the transport protocol", {"task-sdk-python"}),
    ("starting point for a new workflow project", {"wf-scaffolding", "variant-scaffolding"}),
    ("REST endpoint to submit work items and ask for their status", {"workflow-api"}),
    ("alert when a queue is backing up", {"monitoring-service"}),
    ("a worker that calls an API instead of driving a screen", {"non-rpa-worker-core"}),
    ("base container image for bot workers", {"rf-fb-base-image"}),
    ("pause a running workflow and resume it later", {"workflow-manager", "interface"}),
    ("undo a deployment that failed half way", {"workflow-ops"}),
    ("send a task to the right queue for its type", {"task-manager", "akst", "task-sdk-java"}),
    ("turn off the data subscription when a deployment is disabled", {"workflow-manager", "deployment-mgmt"}),
    ("nightly job that deletes old metrics", {"deployment-mgmt"}),
    ("scale a customer's app workers to a new replica count on request", {"interface", "workflow-manager"}),
    ("check a deployment before doing it, without changing anything", {"workflow-ops", "interface"}),
    ("which settings file the generator writes topics into", {"devops-pipeline", "workflow-config"}),
    ("notify the customer's system that their subscription event failed and retry it", {"webhook-service", "webhook-dispatcher"}),
]


def score(variant: str) -> tuple[int, int, float]:
    st = Store(R.DB)
    top1 = top3 = 0
    mrr = 0.0
    for q, want in Q:
        comps = [c["component"] for c in S.components(S.rank(st, q, variant=variant), top=10)]
        pos = next((i for i, c in enumerate(comps) if c in want), None)
        top1 += pos == 0
        top3 += pos is not None and pos < 3
        mrr += 1 / (pos + 1) if pos is not None else 0
    return top1, top3, mrr / len(Q)


if __name__ == "__main__":
    print(f"{len(Q)} requests\n| variant | right component first | in first three | MRR |\n|---|---|---|---|")
    for v in sys.argv[1:] or ["lexical"]:
        a, b, m = score(v)
        print(f"| {v} | {a} | {b} | {m:.2f} |")
