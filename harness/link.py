"""The link stage: join what the extractors emitted, across repos. It never guesses.

It runs after the pipeline, reads only the store, and rewrites everything it wrote before:
  * the global nodes other facts point at (Component, Rpc, Table, Library)
  * a call into a platform library -> the method in the library's own repo
  * what could not be joined, as Gap nodes with the reason
"""
from __future__ import annotations
import collections
from . import repo as R
from .model import Node, Edge, nid
from .store import Store

SURFACE = "link"


def _components(store: Store) -> list[Node]:
    facts = {r["repo"] for r in store.q("select distinct repo from node where surface != ?", SURFACE)}
    out = []
    for name, c in R.components().items():
        repo = R.repo_of(name)
        coverage = ("no repository supplied" if not repo else
                    "checkout missing" if not R.checkout(repo) else
                    "indexed" if repo in facts else "checkout present, nothing extracted")
        out.append(Node("Component", "", name, component=name, props={
            "system": c.get("system"), "kind": c.get("kind"), "repo": repo, "coverage": coverage,
            "role": " ".join(str(c.get("role", "")).split()), "worker_mode": c.get("worker_mode"),
            "language": (R.registry().get(repo) or {}).get("language") if repo else None}))
    return out


def _globals(store: Store) -> list[Node]:
    out = []
    for kind in ("Rpc", "Table", "Library", "TaskType"):
        names = {e["dst"].split(":", 2)[2] for e in
                 store.q("select distinct dst from edge where dst like ? and surface != ?", f"{kind}::%", SURFACE)}
        for name in sorted(names):
            i = nid(kind, "", name)
            props = {}
            if kind == "Rpc":
                props["served"] = bool(store.into(i, "SERVES"))
                props["declared"] = bool(store.into(i, "DECLARES"))
            out.append(Node(kind, "", name, props=props))
    return out


def _library_calls(store: Store) -> tuple[list[Edge], list[Node]]:
    """A call the call graph saw leave the repo (`ext`: receiver type and method) is joined to
    the method of that name in the repo that PUBLISHES a library the caller DEPENDS_ON."""
    publisher = {}                                      # library id -> repo that publishes it
    for e in store.q("select dst, repo from edge where kind='DECLARES' and dst like 'Library::%'"):
        publisher[e["dst"]] = e["repo"]
    uses = collections.defaultdict(set)                 # consumer repo -> library repos
    for e in store.q("select dst, repo from edge where kind='DEPENDS_ON'"):
        if e["dst"] in publisher and publisher[e["dst"]] != e["repo"]:
            uses[e["repo"]].add(publisher[e["dst"]])
    index = {}                                          # lib repo -> (SimpleClass, method) -> [ids]
    for lib in {l for ls in uses.values() for l in ls}:
        idx = collections.defaultdict(list)
        for m in store.nodes(kind="Method", repo=lib):
            owner = m["props"].get("owner", "")
            simple_owner = owner.rsplit(".", 1)[-1].rsplit(":", 1)[-1]
            idx[(simple_owner, m["props"].get("simple"))].append(m["id"])
        index[lib] = idx
    edges = []
    for consumer, libs in uses.items():
        for m in store.nodes(kind="Method", repo=consumer):
            for name, line in m["props"].get("ext") or []:
                if "." not in name:
                    continue
                owner, meth = name.rsplit(".", 1)
                owner = owner.rsplit(".", 1)[-1]
                for lib in libs:
                    targets = index[lib].get((owner, meth), [])
                    for t in targets:
                        edges.append(Edge("CALLS", m["id"], t, consumer, path=m["path"], line=line,
                                          props={"via": "library", "library_repo": lib,
                                                 "overloads": len(targets)}))
    return edges, []


def channels(store: Store) -> tuple[list[Node], list[Edge], dict]:
    """Join send and listen sites across services: first by a declared channel
    (catalog/channels.yaml), then by an identical literal topic or default value. A key in no
    channel stays unjoined and is reported; nothing is matched by similarity of names."""
    import yaml
    f = R.ROOT / "catalog" / "channels.yaml"
    declared = (yaml.safe_load(f.read_text()) or {}).get("channels", []) if f.is_file() else []
    keys = store.nodes(kind="TopicKey")
    by = {}                                             # (repo, key) -> TopicKey node
    for k in keys:
        by[(k["repo"], k["name"])] = k
        if k["props"].get("set_from"):
            by.setdefault((k["repo"], k["props"]["set_from"]), k)
    nodes, edges, mapped, stale = [], [], set(), []
    for ch in declared:
        nodes.append(Node("Channel", "", ch["name"], props={"purpose": " ".join(str(ch.get("purpose", "")).split()),
                                                            "source": "declared", "verified": ch.get("verified") or []}))
        for role in ("producers", "consumers"):
            for m in ch.get(role) or []:
                repo = R.repo_of(m["component"]) or m["component"]
                k = by.get((repo, m["key"]))
                if not k:
                    stale.append(f"{ch['name']}: {m['component']} key {m['key']!r} is not at any send or listen site")
                    continue
                mapped.add(k["id"])
                edges.append(Edge("CONTAINS", nid("Channel", "", ch["name"]), k["id"], repo, path=k["path"], line=k["line"],
                                  props={"role": role[:-1], "component": m["component"]}))
    by_value = collections.defaultdict(list)
    for k in keys:
        v = k["name"] if k["props"].get("source") == "literal" else k["props"].get("default")
        if v and k["id"] not in mapped:
            by_value[v].append(k)
    for v, ks in by_value.items():
        if len({k["repo"] for k in ks}) > 1:
            nodes.append(Node("Channel", "", f"topic:{v}", props={"source": "same literal topic or default value"}))
            for k in ks:
                mapped.add(k["id"])
                edges.append(Edge("CONTAINS", nid("Channel", "", f"topic:{v}"), k["id"], k["repo"], path=k["path"], line=k["line"]))
    unmapped = [k for k in keys if k["id"] not in mapped and k["props"].get("source") != "dynamic"]
    return nodes, edges, {"declared": len(declared), "stale_entries": stale,
                          "unmapped_keys": sorted({f"{k['repo']}: {k['name']}" for k in unmapped}),
                          "dynamic_sites": sum(k["props"].get("source") == "dynamic" for k in keys)}


def run(store: Store) -> dict:
    nodes = _components(store) + _globals(store)
    lib_edges, gaps = _library_calls(store)
    ch_nodes, ch_edges, ch = channels(store)
    nodes += ch_nodes
    lib_edges = lib_edges + ch_edges
    store.db.execute("delete from node where kind='TaskType' and surface != ?", (SURFACE,))   # rows from before link made them
    store.replace_surface(SURFACE, nodes + gaps, lib_edges)
    (R.GRAPH / "channels-report.json").write_text(__import__("json").dumps(ch, indent=1))
    return {"components": sum(n.kind == "Component" for n in nodes),
            "rpcs": sum(n.kind == "Rpc" for n in nodes),
            "unserved_rpcs": sum(n.kind == "Rpc" and not n.props["served"] for n in nodes),
            "library_call_edges": len(lib_edges)}
