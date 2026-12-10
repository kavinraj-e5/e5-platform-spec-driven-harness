"""The one fact model: every fact the harness holds is a Node or an Edge.

A node is a thing in the code or the estate; an edge is a relation between two things, seen
at one place in the code. Adding a kind is one line here; storage and query need no change.
"""
from __future__ import annotations
from dataclasses import dataclass, field

NODE_KINDS = {
    "Component",    # a catalog component (a deployable, a role of a multi-role binary, a library)
    "Method",       # a method or function, with its file and line range
    "EntryPoint",   # where work enters: main, gRPC method, REST route, GraphQL field, listener, scheduler, poller
    "Rpc",          # Service.Method, as the proto declares it (global: repo is "")
    "Message",      # proto message, enum or GraphQL type
    "Table",        # a database table (global)
    "Channel",      # a logical Kafka channel, from catalog/channels.yaml (global)
    "TopicKey",     # the config key a service uses to name a topic
    "TaskType",     # a task identifier seen in code: type, name or command (global)
    "ConfigKey",    # a config key the code reads
    "ExternalEndpoint",  # an HTTP endpoint outside the platform
    "Library",      # a published artifact (global)
    "DeployUnit",   # a Dockerfile, chart or pipeline that deploys a component
    "Constant",     # a named constant or literal the code uses, with its value
    "Gap",          # something the harness knows it does not know (unresolved, dynamic, not indexed)
}
EDGE_KINDS = {
    "CALLS", "SERVES", "CALLS_RPC", "PRODUCES", "CONSUMES", "SENDS_TASK", "HANDLES_TASK",
    "READS", "WRITES", "READS_CONFIG", "CALLS_HTTP", "DEPENDS_ON", "DEPLOYED_AS",
    "DECLARES", "CONTAINS", "ENTERS", "USES", "UNRESOLVED",
}


def nid(kind: str, repo: str, name: str) -> str:
    """A stable id: it does not change when the code moves to another line."""
    return f"{kind}:{repo}:{name}"


@dataclass
class Node:
    kind: str
    repo: str                      # "" for a global node (Rpc, Table, Channel, TaskType, Library)
    name: str
    component: str | None = None
    commit: str | None = None
    path: str | None = None
    line: int | None = None
    end_line: int | None = None
    props: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.kind not in NODE_KINDS:
            raise ValueError(f"unknown node kind {self.kind!r}")

    @property
    def id(self) -> str:
        return nid(self.kind, self.repo, self.name)


@dataclass
class Edge:
    kind: str
    src: str                       # node id
    dst: str                       # node id; may name a node another repo or the link stage provides
    repo: str                      # the repo whose code shows this relation
    commit: str | None = None
    path: str | None = None
    line: int | None = None
    props: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.kind not in EDGE_KINDS:
            raise ValueError(f"unknown edge kind {self.kind!r}")
