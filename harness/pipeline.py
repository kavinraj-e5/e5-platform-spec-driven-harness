"""Run the surfaces over the repos. One repo or one surface failing never stops the others.

A surface is a function `(repo) -> (nodes, edges)` registered by name. It reads the checkout
and returns facts; it never writes a file and never imports another surface. The pipeline
owns storage: facts are recorded against the repo's commit, a repo whose commit has not
moved is skipped, and a failure keeps the facts of the last good run.
"""
from __future__ import annotations
import time, traceback
from typing import Callable
from . import repo as R
from .model import Node, Edge
from .store import Store

Surface = Callable[[str], tuple[list[Node], list[Edge]]]
SURFACES: dict[str, Surface] = {}
AFTER: dict[str, list[str]] = {}
STORE: Store | None = None          # set while a run is in progress, for surfaces that build on another


def surface(name: str, after: list[str] | None = None):
    """Register a surface. `after` names surfaces whose facts it reads from the store."""
    def deco(fn: Surface) -> Surface:
        SURFACES[name] = fn
        AFTER[name] = after or []
        return fn
    return deco


def _ordered(names: list[str]) -> list[str]:
    out: list[str] = []
    def visit(n):
        if n in out:
            return
        for d in AFTER.get(n, []):
            if d in SURFACES:
                visit(d)
        out.append(n)
    for n in sorted(names):
        visit(n)
    return [n for n in out if n in names]


def enclosing(repo: str, path: str, line: int) -> str | None:
    """The id of the method whose line range holds this line (from the `calls` surface)."""
    r = STORE.q("select id from node where kind='Method' and repo=? and path=? and line<=? and "
                "coalesce(end_line,line)>=? order by line desc limit 1", repo, path, line, line)
    return r[0]["id"] if r else None


def run(store: Store, repos: list[str] | None = None, surfaces: list[str] | None = None,
        force: bool = False, log=print) -> dict:
    global STORE
    STORE = store
    summary = {"ok": 0, "skipped": 0, "failed": []}
    for repo in repos or sorted(R.registry()):
        commit = R.commit(repo)
        if commit is None:
            for s in surfaces or sorted(SURFACES):
                store.failed(repo, s, None, "no checkout under platform/ (run ./e5 sync all)")
            summary["failed"].append((repo, "*", "no checkout"))
            continue
        for s in _ordered(surfaces or list(SURFACES)):
            if not force and store.done(repo, s, commit):
                summary["skipped"] += 1
                continue
            t = time.time()
            try:
                nodes, edges, *rest = SURFACES[s](repo)   # a surface may also return text chunks for search
                chunks = rest[0] if rest else []
                for n in nodes:
                    n.component = n.component or R.component_of(repo, n.path)
                for c in chunks:
                    c["component"] = c.get("component") or R.component_of(repo, c["path"])
                store.replace(repo, s, nodes, edges, commit, chunks)
                summary["ok"] += 1
                log(f"  {repo:28} {s:12} {len(nodes):6} nodes {len(edges):6} edges  {time.time() - t:.1f}s")
            except Exception as e:                       # isolate: record, keep old facts, go on
                store.failed(repo, s, commit, f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=4)}")
                summary["failed"].append((repo, s, f"{type(e).__name__}: {e}"))
                log(f"  {repo:28} {s:12} FAILED {type(e).__name__}: {e}")
    return summary
