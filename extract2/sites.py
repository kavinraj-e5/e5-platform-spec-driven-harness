"""What each method is annotated with, which constants and config keys it uses, and where
work enters the service. Read from the syntax tree (Java) or the stdlib `ast` (Python).

The tree is needed for exactly three things a text search cannot do reliably: which method
holds a site, what value a constant has, and what an annotation's arguments are. Trees are
parsed and dropped; only facts are kept.
"""
from __future__ import annotations
import ast, re
from pathlib import Path
import tree_sitter_java as tsj
from tree_sitter import Language, Parser
from harness import repo as R, pipeline
from harness.model import Node, Edge, nid
from harness.pipeline import surface

_JAVA = Parser(Language(tsj.language()))
UPPER = re.compile(r"^[A-Z][A-Z0-9]*(_[A-Z0-9]+)+$|^[A-Z]{3,}[A-Z0-9]*$")
# annotation -> the kind of entry point it declares
ENTRY = {"KafkaListener": "kafka-listener", "Scheduled": "scheduler", "Schedules": "scheduler",
         "GetMapping": "rest", "PostMapping": "rest", "PutMapping": "rest", "DeleteMapping": "rest",
         "PatchMapping": "rest", "RequestMapping": "rest", "QueryMapping": "graphql",
         "MutationMapping": "graphql", "SchemaMapping": "graphql", "SubscriptionMapping": "graphql",
         "EventListener": "event-listener", "PostConstruct": "startup", "StreamListener": "kafka-listener"}
CONFIG_CALLS = {"getenv", "getEnv", "getProperty", "getConfigValue", "getRequiredProperty"}
MAX_LITERAL = 90


def _t(n, src: bytes) -> str:
    return src[n.start_byte:n.end_byte].decode("utf8", "replace")


def _walk(n):
    stack = [n]
    while stack:
        x = stack.pop()
        yield x
        stack.extend(reversed(x.children))


def _annotations(decl, src) -> list[tuple[str, str, int]]:
    out = []
    for c in decl.children:
        if c.type == "modifiers":
            for a in c.children:
                if a.type in ("annotation", "marker_annotation"):
                    name = a.child_by_field_name("name")
                    args = a.child_by_field_name("arguments")
                    out.append((_t(name, src).rsplit(".", 1)[-1], _t(args, src)[1:-1] if args else "",
                                a.start_point[0] + 1))
    return out


def _java_file(repo: str, path: str, src: bytes, consts: dict, nodes: list, edges: list):
    tree = _JAVA.parse(src)
    for cls in _walk(tree.root_node):
        if cls.type not in ("class_declaration", "interface_declaration", "enum_declaration", "record_declaration"):
            continue
        cname = _t(cls.child_by_field_name("name"), src)
        cls_ann = _annotations(cls, src)
        prefix = next((a[1] for a in cls_ann if a[0] == "RequestMapping"), "")
        body = cls.child_by_field_name("body")
        if body is None:
            continue
        for m in body.children:
            if m.type == "field_declaration":            # @Value("${key:default}") on a field
                for an, args, line in _annotations(m, src):
                    if an == "Value":
                        for key in re.findall(r"\$\{([^}:]+)", args):
                            var = next((_t(v.child_by_field_name("name"), src) for v in m.children
                                        if v.type == "variable_declarator"), "")
                            nodes.append(Node("ConfigKey", repo, key, path=path, line=line,
                                              props={"read_by": f"{cname}.{var}", "via": "@Value", "expr": args[:120]}))
                continue
            if m.type not in ("method_declaration", "constructor_declaration"):
                continue
            line = m.child_by_field_name("name").start_point[0] + 1
            mid = pipeline.enclosing(repo, path, line)
            mname = _t(m.child_by_field_name("name"), src)
            anns = _annotations(m, src)
            for an, args, aline in anns:
                kind = ENTRY.get(an)
                if kind:
                    n = Node("EntryPoint", repo, f"{kind}:{cname}.{mname}", path=path, line=line,
                             props={"mechanism": kind, "annotation": an,
                                    "args": (prefix + " " + args).strip()[:300]})
                    nodes.append(n)
                    if mid:
                        edges.append(Edge("ENTERS", n.id, mid, repo, path=path, line=line))
            if mname == "main" and "static" in _t(m, src)[:200] and "String[]" in _t(m, src)[:300]:
                n = Node("EntryPoint", repo, f"main:{cname}.main", path=path, line=line, props={"mechanism": "main"})
                nodes.append(n)
                if mid:
                    edges.append(Edge("ENTERS", n.id, mid, repo, path=path, line=line))
            if not mid or m.child_by_field_name("body") is None:
                continue
            seen = set()
            def use(name: str, value, ln: int, what: str):
                key = (name, value)
                if key in seen:
                    return
                seen.add(key)
                edges.append(Edge("USES", mid, nid("Constant", repo, name), repo, path=path, line=ln,
                                  props={"value": value, "what": what}))
            for x in _walk(m.child_by_field_name("body")):
                ln = x.start_point[0] + 1
                if x.type == "field_access":
                    fld = _t(x.child_by_field_name("field"), src)
                    owner = _t(x.child_by_field_name("object"), src).rsplit(".", 1)[-1]
                    if UPPER.match(fld) or (owner[:1].isupper() and owner.isidentifier() and fld[:1].isupper()):
                        use(f"{owner}.{fld}", consts.get(f"{owner}.{fld}"), ln, "constant")   # incl. enum members
                elif x.type == "identifier" and UPPER.match(_t(x, src)) and x.parent.type != "field_access":
                    nm = _t(x, src)
                    use(f"{cname}.{nm}" if f"{cname}.{nm}" in consts else nm,
                        consts.get(f"{cname}.{nm}", consts.get(nm)), ln, "constant")
                elif x.type == "string_literal":
                    v = _t(x, src)[1:-1]
                    if 3 <= len(v) <= MAX_LITERAL and re.search(r"[A-Za-z]{3}", v) and " " not in v.strip():
                        use(f'"{v}"', v, ln, "literal")
                elif x.type == "method_invocation":
                    nm = _t(x.child_by_field_name("name"), src)
                    args = x.child_by_field_name("arguments")
                    if nm in CONFIG_CALLS and args is not None and args.named_child_count:
                        a0 = args.named_children[0]
                        key = _t(a0, src)[1:-1] if a0.type == "string_literal" else consts.get(_t(a0, src).rsplit(".", 1)[-1]) or consts.get(_t(a0, src))
                        if key:
                            edges.append(Edge("READS_CONFIG", mid, nid("ConfigKey", repo, key), repo,
                                              path=path, line=ln, props={"via": nm}))


def _java_constants(files: list[tuple[str, bytes]]) -> dict:
    """Class.NAME and NAME -> the literal a `static final` field or an enum constant holds."""
    out, pat = {}, re.compile(
        r"static\s+final\s+\w+(?:<[^>]*>)?\s+([A-Z][A-Z0-9_]*)\s*=\s*(\"(?:[^\"\\\\]|\\\\.)*\"|-?\d+[lLdDfF]?|true|false)\s*;")
    for path, src in files:
        cname = Path(path).stem
        for m in pat.finditer(src.decode("utf8", "replace")):
            v = m.group(2)[1:-1] if m.group(2).startswith('"') else m.group(2)
            out[f"{cname}.{m.group(1)}"] = v
            out.setdefault(m.group(1), v)
    return out


def _py_constants(texts: list[str]) -> dict:
    """NAME -> value for module-level `NAME = "literal"` across a repo. A name that holds
    different values in different modules is left out rather than guessed."""
    out, clash = {}, set()
    for text in texts:
        for m in re.finditer(r"^([A-Z][A-Z0-9_]*)\s*(?::\s*\w+\s*)?=\s*([\"'])([^\"'\n]*)\2\s*(?:#.*)?$", text, re.M):
            if out.setdefault(m.group(1), m.group(3)) != m.group(3):
                clash.add(m.group(1))
    return {k: v for k, v in out.items() if k not in clash}


def _py_file(repo: str, path: str, text: str, nodes: list, edges: list, shared: dict | None = None):
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return
    consts = {**(shared or {}), **{t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign)
              and isinstance(n.value, ast.Constant) and isinstance(n.value.value, (str, int))
              for t in n.targets if isinstance(t, ast.Name)}}
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        mid = pipeline.enclosing(repo, path, fn.lineno)
        for d in fn.decorator_list:
            txt = ast.unparse(d)
            m = re.match(r"(\w+)\.(get|post|put|delete|patch|route|on_event|task|command)\((.*)\)$", txt, re.S)
            if m:
                kind = "rest" if m.group(2) in ("get", "post", "put", "delete", "patch", "route") else m.group(2)
                n = Node("EntryPoint", repo, f"{kind}:{Path(path).stem}.{fn.name}", path=path, line=fn.lineno,
                         props={"mechanism": kind, "annotation": f"{m.group(1)}.{m.group(2)}", "args": m.group(3)[:300]})
                nodes.append(n)
                if mid:
                    edges.append(Edge("ENTERS", n.id, mid, repo, path=path, line=fn.lineno))
        if not mid:
            continue
        seen = set()
        for x in ast.walk(fn):
            ln = getattr(x, "lineno", fn.lineno)
            if isinstance(x, ast.Call):
                f = ast.unparse(x.func)
                if f in ("os.getenv", "os.environ.get", "getenv", "environ.get") and x.args and isinstance(x.args[0], ast.Constant):
                    edges.append(Edge("READS_CONFIG", mid, nid("ConfigKey", repo, str(x.args[0].value)), repo,
                                      path=path, line=ln, props={"via": f}))
            elif isinstance(x, ast.Subscript) and ast.unparse(x.value) in ("os.environ", "environ") \
                    and isinstance(x.slice, ast.Constant):
                edges.append(Edge("READS_CONFIG", mid, nid("ConfigKey", repo, str(x.slice.value)), repo,
                                  path=path, line=ln, props={"via": "os.environ[]"}))
            elif isinstance(x, ast.Name) and UPPER.match(x.id) and (x.id, 0) not in seen:
                seen.add((x.id, 0))
                edges.append(Edge("USES", mid, nid("Constant", repo, x.id), repo, path=path, line=ln,
                                  props={"value": consts.get(x.id), "what": "constant"}))
            elif isinstance(x, ast.Attribute) and UPPER.match(x.attr) and (x.attr, 1) not in seen:
                seen.add((x.attr, 1))
                edges.append(Edge("USES", mid, nid("Constant", repo, ast.unparse(x)[-80:]), repo, path=path, line=ln,
                                  props={"value": consts.get(x.attr), "what": "constant"}))
            elif isinstance(x, ast.Constant) and isinstance(x.value, str) and 3 <= len(x.value) <= MAX_LITERAL \
                    and " " not in x.value.strip() and re.search(r"[A-Za-z]{3}", x.value) and (x.value, 2) not in seen:
                seen.add((x.value, 2))
                edges.append(Edge("USES", mid, nid("Constant", repo, f'"{x.value}"'), repo, path=path, line=ln,
                                  props={"value": x.value, "what": "literal"}))


def py_sources(root) -> list[tuple[str, str]]:
    out = []
    for p in root.rglob("*.py"):
        path = p.relative_to(root).as_posix()
        if not R.is_test(path) and "/site-packages/" not in path and "/.venv" not in path:
            out.append((path, p.read_text(errors="replace")))
    return out


@surface("sites", after=["calls"])
def sites(repo: str):
    root = R.checkout(repo)
    nodes, edges = [], []
    java = [(p.relative_to(root).as_posix(), p.read_bytes()) for p in root.rglob("*.java")
            if not R.is_test(p.relative_to(root).as_posix()) and "/build/" not in p.as_posix()]
    consts = _java_constants(java)
    for path, src in java:
        _java_file(repo, path, src, consts, nodes, edges)
    py = py_sources(root)
    shared = _py_constants([t for _, t in py])
    for path, text in py:
        _py_file(repo, path, text, nodes, edges, shared)
    uniq = {}
    for n in nodes:                                     # one ConfigKey node per key; keep every read site
        if n.id in uniq and n.kind == "ConfigKey":
            uniq[n.id].props.setdefault("also_read_by", []).append(n.props.get("read_by"))
        else:
            uniq.setdefault(n.id, n)
    return list(uniq.values()), edges
