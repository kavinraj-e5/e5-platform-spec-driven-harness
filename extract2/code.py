"""The code surfaces: methods and calls, RPCs served and called, declared contracts, entry
points and build dependencies. Each reads the repo's checkout through the proven parsers
(tools/call_graph.py, tools/rpc_graph.py, extract/declared/*, tools/codegraph.py,
tools/build_graph.py) and turns their rows into nodes and edges with stable ids.

Three corrections are applied on the way:
  * a served RPC must be declared in a proto service (helper methods were listed as RPCs)
  * nothing is taken from test sources
  * a fact's component comes from the file it is in, not from the repo
"""
from __future__ import annotations
import bisect, collections, functools, re, sys
from pathlib import Path
from harness import repo as R
from harness.model import Node, Edge, nid
from harness.pipeline import surface

for _d in ("tools", ""):                                # the parsers live in tools/ and extract/
    _p = str(R.ROOT / _d)
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _calls(repo: str, root: Path) -> list[dict]:
    import call_graph as CG
    lang = R.registry()[repo].get("language")
    if lang == "java":
        return CG.java_rows(repo, root)
    if lang == "python":
        import lsp_client as L
        cmd = L.find_pyright()
        if not cmd:
            raise RuntimeError("pyright-langserver is not installed (pipx install pyright); "
                               "the Python call graph needs it")
        return CG.python_rows(repo, root, cmd)
    return []


def _rpcs(repo: str, root: Path) -> list[dict]:
    import rpc_graph as RG
    out = []
    for f in sorted(root.rglob("*.java")) + sorted(root.rglob("*.py")):
        path = f.relative_to(root).as_posix()
        if "/test" in path or path.startswith("test") or "generated" in path or "_pb2" in f.name or "/build/" in path:
            continue
        src = f.read_bytes()
        try:
            if f.suffix == ".java" and re.search(rb"ImplBase|Stub\b|Grpc\.", src):
                RG._java(repo, path, src, out)
            elif f.suffix == ".py" and b"_pb2_grpc" in src:
                RG._python(repo, path, src.decode("utf8", "replace"), out)
        except Exception:                               # one unparsable file loses only its own sites
            continue
    return [{"kind": k, "service": s, "rpc": r, "path": p, "line": l} for k, s, r, p, l in sorted(set(out))]


def _extractors(repo: str) -> set[str]:
    import catalog as C
    names = set()
    for c in R.components_of(repo):
        try:
            names |= set(C.resolve_profile(c).runs)
        except KeyError:
            pass
    return names


def _declared(repo: str, root: Path, only: set[str] | None = None) -> list[dict]:
    import extractors as X
    out = []
    for name in sorted(only if only is not None else _extractors(repo)):
        fn = X.EXTRACTORS.get(name)
        if fn:
            out += fn(repo, root)
    return out


def _entries(repo: str, root: Path) -> list[dict]:
    """ponytail: tools/codegraph.py reads a bare mirror; it is pointed at the checkout here.
    Move its four detectors into this package when that file is retired."""
    import codegraph as CGR, catalog as C
    CGR._ref_for = lambda r: "checkout"
    CGR._tree = lambda r, ref: [f.relative_to(R.checkout(r)).as_posix() for f in R.checkout(r).rglob("*")
                                if f.is_file() and ".git/" not in f.as_posix()]
    CGR._show = lambda r, ref, path: (R.checkout(r) / path).read_text(errors="replace")
    cat, out = C.load()["Component"], []
    for c in R.components_of(repo):
        for e in CGR.entrypoints(c, cat[c]) if c in cat else []:
            out.append({"kind": "EntryPoint", "name": e["name"], "path": e["path"], "line": e["line"],
                        "props": {"mechanism": e["kind"], "op": e["op"], "curated": e.get("curated", False)}})
    return out


def _build(repo: str, root: Path) -> list[dict]:
    import build_graph as BG
    files = {f.relative_to(root).as_posix(): f for f in root.rglob("*") if f.is_file()
             and len(f.relative_to(root).parts) <= 3 and ".git" not in f.relative_to(root).parts}
    build = {p: f.read_text(errors="replace") for p, f in files.items() if f.name in BG.BUILD_FILES}
    out = []
    for p, f in sorted(files.items()):
        if f.name.startswith("Dockerfile"):
            out += BG.image_bases_from_text(repo, p, f.read_text(errors="replace"), None, None)
    root_name = next((m.group(1) for p, b in build.items() if Path(p).name.startswith("settings.gradle") and "/" not in p
                      for m in [BG._ROOTNAME.search(b)] if m), None)
    for p, body in sorted(build.items()):
        if Path(p).name.startswith("settings.gradle"):
            continue
        if p == "pyproject.toml" and BG._py_meta(body):
            pm = BG._py_meta(body)
            out.append({"kind": "Publishes", "path": p, "group": "pypi", "artifact": pm.group(1), "version": pm.group(2)})
        g, v = BG._GROUP.search(body), BG._VERSION.search(body)
        if g and v and p.startswith("build.gradle"):
            a = BG._ARTIFACT_ID.search(body)
            out.append({"kind": "Publishes", "path": p, "group": g.group(1),
                        "artifact": a[1] if a else root_name, "version": v.group(1)})
        for grp, art, ver, cfg in BG._deps(p, body):
            out.append({"kind": "DependsOnArtifact", "path": p, "group": grp, "artifact": art,
                        "version": ver, "configuration": cfg})
    return out


_LIVE = {"call-facts": _calls, "rpc-facts": _rpcs, "facts": _declared, "code-facts": _entries, "build-facts": _build}


class _Rows:
    """rows[repo] -> what one parser finds in that repo's checkout, read once per run."""
    def __init__(self, name: str):
        self.fn, self.cache = _LIVE[name], {}

    def __getitem__(self, repo: str) -> list[dict]:
        if repo not in self.cache:
            root = R.checkout(repo)
            self.cache[repo] = self.fn(repo, root) if root else []
        return self.cache[repo]


@functools.lru_cache(maxsize=None)
def _rows(name: str) -> _Rows:
    return _Rows(name)


@functools.lru_cache(maxsize=None)
def _methods(repo: str) -> tuple[dict, dict]:
    """old call-fact id -> stable name, and path -> sorted [(line, end, name)] for containment."""
    rows = [r for r in _rows("call-facts")[repo] if not R.is_test(r["path"])]
    seen, name_of, by_path = collections.Counter(), {}, collections.defaultdict(list)
    for r in sorted(rows, key=lambda r: (r["owner"], r["name"], r["line"])):
        sep = "#" if r["lang"] == "java" else ":"
        base = f"{r['owner']}{sep}{r['name']}" if r["lang"] == "java" else r["id"]
        seen[base] += 1
        name_of[r["id"]] = base if seen[base] == 1 else f"{base}~{seen[base]}"   # overloads
        by_path[r["path"]].append((r["line"], r.get("end") or r["line"], name_of[r["id"]]))
    for v in by_path.values():
        v.sort()
    return name_of, by_path


def enclosing(repo: str, path: str, line: int) -> str | None:
    """The id of the method whose line range holds this line, or None."""
    spans = _methods(repo)[1].get(path) or []
    i = bisect.bisect_right(spans, (line, float("inf"), "")) - 1
    while i >= 0:
        s, e, name = spans[i]
        if s <= line <= e:
            return nid("Method", repo, name)
        i -= 1
    return None


@surface("calls")
def calls(repo: str):
    name_of, _ = _methods(repo)
    nodes, edges = [], []
    for r in _rows("call-facts")[repo]:
        if r["id"] not in name_of:
            continue
        me = nid("Method", repo, name_of[r["id"]])
        nodes.append(Node("Method", repo, name_of[r["id"]], path=r["path"], line=r["line"],
                          end_line=r.get("end"),
                          props={"lang": r["lang"], "owner": r["owner"], "simple": r["name"],
                                 "ext": r.get("ext") or [], "unresolved": r.get("unresolved") or []}))
        for callee, line in r.get("calls") or []:
            if callee in name_of:
                edges.append(Edge("CALLS", me, nid("Method", repo, name_of[callee]), repo,
                                  path=r["path"], line=line))
    return nodes, edges


@functools.lru_cache(maxsize=None)
def _declared_rpcs() -> set:
    """Service.Method for every RPC a proto declares, lower-cased method (Java stubs camelCase it)."""
    out = set()
    for repo in R.registry():                           # only the proto parser, over every checkout
        root = R.checkout(repo)
        for f in _declared(repo, root, {"proto"}) if root else []:
            if f["kind"] == "GrpcRpc":
                p = f.get("props") or {}
                out.add((p.get("service"), (p.get("rpc") or "").lower()))
    return out


def _rpc_id(service: str, rpc: str) -> str:
    return nid("Rpc", "", f"{service}.{rpc[:1].upper()}{rpc[1:]}")


@surface("rpc")
def rpc(repo: str):
    nodes, edges = [], []
    for r in _rows("rpc-facts")[repo]:
        if R.is_test(r["path"]):
            continue
        if r["kind"] == "ServesRpc" and (r["service"], r["rpc"].lower()) not in _declared_rpcs():
            continue                                    # a helper method, not an RPC
        src = enclosing(repo, r["path"], r["line"])
        if not src:                                     # keep the fact; say what is missing
            n = Node("Gap", repo, f"rpc-site:{r['path']}:{r['line']}", path=r["path"], line=r["line"],
                     props={"why": "no method in the call graph holds this line"})
            nodes.append(n); src = n.id
        edges.append(Edge("SERVES" if r["kind"] == "ServesRpc" else "CALLS_RPC", src,
                          _rpc_id(r["service"], r["rpc"]), repo, path=r["path"], line=r["line"]))
    return nodes, edges


_DECLARED = {"GrpcRpc": "Rpc", "ProtoMessage": "Message", "ProtoEnum": "Message",
             "GraphQLType": "Message", "Table": "Table", "ConfigKey": "ConfigKey"}


@surface("declared")
def declared(repo: str):
    nodes, edges, seen = [], [], set()
    comp_id = lambda path: nid("Component", "", R.component_of(repo, path) or repo)
    for f in _rows("facts")[repo]:
        path, props = f.get("path") or "", dict(f.get("props") or {})
        if R.is_test(path):
            continue
        k = f["kind"]
        if k in ("Table", "GrpcRpc"):                   # global things: this repo DECLARES them
            name = f["name"] if k == "Table" else f"{props['service']}.{props['rpc'][:1].upper()}{props['rpc'][1:]}"
            edges.append(Edge("DECLARES", comp_id(path), nid(_DECLARED[k], "", name), repo,
                              path=path, line=f.get("line"), props=props))
        elif k in _DECLARED:
            name = props.get("key") or f["name"]
            if (k, name) in seen:
                continue
            seen.add((k, name))
            props["declared_kind"] = k
            nodes.append(Node(_DECLARED[k], repo, name, path=path, line=f.get("line"), props=props))
        elif k == "GraphQLRootField":
            nodes.append(Node("EntryPoint", repo, f"graphql:{f['name']}", path=path, line=f.get("line"),
                              props={"mechanism": "graphql", **props}))
        elif k in ("RpaKeyword", "Handler", "WorkerRole"):
            mech = {"RpaKeyword": "rpa-keyword", "Handler": "task-handler", "WorkerRole": "worker-role"}[k]
            nodes.append(Node("EntryPoint", repo, f"{mech}:{f['name']}", path=path, line=f.get("line"),
                              props={"mechanism": mech, **{a: b for a, b in props.items() if isinstance(b, (str, int, bool))}}))
        elif k in ("RoutingRule", "EventType", "DbBinding"):
            label = f["name"] if k != "RoutingRule" else ",".join(props.get("task_names") or []) or f["name"]
            if (k, label, path) not in seen:
                seen.add((k, label, path))
                nodes.append(Node("Constant", repo, f"{k}:{label}@{path}:{f.get('line')}", path=path, line=f.get("line"),
                                  props={"what": k, "value": label, **{a: b for a, b in props.items() if isinstance(b, (str, int, bool, list))}}))
        elif k == "TableChange":
            edges.append(Edge("DECLARES", comp_id(path), nid("Table", "", props["table"]), repo,
                              path=path, line=f.get("line"), props=props))
    return nodes, edges


@surface("entry")
def entry(repo: str):
    """main, gRPC implementations, GraphQL resolvers, listeners and task pollers."""
    nodes, edges, owner = [], [], set()
    for f in _rows("code-facts")[repo]:
        if R.is_test(f["path"]):
            continue
        name = f"{(f.get('props') or {}).get('mechanism', 'entry')}:{f['name']}"
        if (name, f["path"]) not in owner and name in {k for k, _ in owner}:
            name += "~" + Path(f["path"]).stem          # two classes with the same listener method name
        owner.add((name, f["path"]))
        n = Node("EntryPoint", repo, name, path=f["path"], line=f["line"], props=f.get("props") or {})
        nodes.append(n)
        m = enclosing(repo, f["path"], f["line"])
        if m:
            edges.append(Edge("ENTERS", n.id, m, repo, path=f["path"], line=f["line"]))
    uniq = {n.id: n for n in nodes}
    return list(uniq.values()), edges


@surface("build")
def build(repo: str):
    nodes, edges = [], []
    me = nid("Component", "", R.component_of(repo, None) or repo)
    for f in _rows("build-facts")[repo]:
        if f["kind"] == "DependsOnArtifact":
            edges.append(Edge("DEPENDS_ON", me, nid("Library", "", f["artifact"]), repo, path=f.get("path"),
                              props={"version": f.get("version"), "group": f.get("group"),
                                     "configuration": f.get("configuration")}))
        elif f["kind"] == "Publishes":
            edges.append(Edge("DECLARES", me, nid("Library", "", f["artifact"]), repo, path=f.get("path"),
                              props={"version": f.get("version"), "group": f.get("group")}))
        elif f["kind"] == "BuildsFromImage":
            nodes.append(Node("DeployUnit", repo, f"image:{f.get('path')}:{f.get('line')}", path=f.get("path"),
                              line=f.get("line"), props={"image": f.get("image"), "tag": f.get("tag")}))
    return nodes, edges
