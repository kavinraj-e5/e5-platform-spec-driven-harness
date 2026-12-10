"""Where code sends to Kafka and where it listens, and what names the topic at each site.

A site is found by the library call it goes through (extract2/sinks.yaml), using the receiver
type the call graph already resolved. For each site the topic argument is traced back, inside
the class, to what names it: a literal, a `@Value` key, a config getter, or a value that only
exists at run time (recorded as `dynamic`, never guessed).

The key is a per-service handle. Which keys mean the same channel is declared in
catalog/channels.yaml and checked by the gate; this extractor does not infer it.
"""
from __future__ import annotations
import ast, functools, re
from pathlib import Path
import yaml
import tree_sitter_java as tsj
from tree_sitter import Language, Parser
from harness import repo as R, pipeline
from harness.model import Node, Edge, nid
from harness.pipeline import surface

_JAVA = Parser(Language(tsj.language()))


@functools.lru_cache(maxsize=None)
def sinks() -> dict:
    return yaml.safe_load((Path(__file__).parent / "sinks.yaml").read_text())


def _t(n, src) -> str:
    return src[n.start_byte:n.end_byte].decode("utf8", "replace")


def _walk(n):
    stack = [n]
    while stack:
        x = stack.pop()
        yield x
        stack.extend(reversed(x.children))


_GENERIC = {"getValue", "getInstance", "getConfig", "getConfigs", "getTopic", "getTopicName", "getPlatformConfig"}
_NOISE = {"trim", "toString", "strip", "name", "get", "orElseThrow", "build", "toLowerCase", "toUpperCase"}


def _key_from_expr(text: str) -> dict:
    m = re.search(r"\$\{([^}:]+)(?::([^}]*))?\}", text)
    if m:
        return {"key": m.group(1), "source": "property", **({"default": m.group(2)} if m.group(2) else {})}
    m = re.search(r"#\{([^}]+)\}", text)
    if m:
        return {"key": m.group(1).strip(), "source": "spel"}
    calls = [c for c in re.findall(r"\b(\w+)\(\)", text) if c not in _NOISE]     # the last no-argument call names it:
    if calls:                                                                    # cfg.getTopics().getAkstInbound(), cfg.tmCommandTopic()
        specific = [c for c in calls if c not in _GENERIC] or calls
        g = re.sub(r"^(?:get|is)(?=[A-Z])", "", specific[-1])
        return {"key": g[0].lower() + g[1:], "source": "getter", "expr": " ".join(text.split())[:160]}
    return {}


def _resolve(expr, src, method, cls, consts: dict, depth: int = 0) -> dict:
    """What names the topic in this expression."""
    while True:                                          # new ProducerRecord<>(topic, ..) and topic.trim(): look inside
        if expr.type == "object_creation_expression" and expr.child_by_field_name("arguments").named_children:
            expr = expr.child_by_field_name("arguments").named_children[0]
        elif expr.type == "method_invocation" and expr.child_by_field_name("object") is not None \
                and _t(expr.child_by_field_name("name"), src) in _NOISE:
            expr = expr.child_by_field_name("object")
        else:
            break
    text = _t(expr, src)
    if expr.type == "string_literal":
        return _key_from_expr(text) or {"key": text[1:-1], "source": "literal"}
    if expr.type in ("method_invocation", "field_access") or "(" in text:
        k = _key_from_expr(text)
        if k:
            return k
        if expr.type == "field_access":
            f = _t(expr.child_by_field_name("field"), src)
            return {"key": consts.get(f, f), "source": "constant" if f in consts else "field"}
    if expr.type == "identifier" and depth < 4:
        if text in consts:
            return {"key": consts[text], "source": "constant", "name": text}
        for d in _walk(method):                         # a local variable: follow its initialiser
            if d.type == "variable_declarator" and _t(d.child_by_field_name("name"), src) == text \
                    and d.child_by_field_name("value") is not None and d.start_byte < expr.start_byte:
                return _resolve(d.child_by_field_name("value"), src, method, cls, consts, depth + 1)
        body = cls.child_by_field_name("body")
        for f in (body.children if body is not None else []):   # a field: @Value, or its initialiser
            if f.type == "field_declaration" and any(
                    v.type == "variable_declarator" and _t(v.child_by_field_name("name"), src) == text for v in f.children):
                k = _key_from_expr(_t(f, src))
                if k:
                    return k
                return {"key": text, "source": "field", "note": "set elsewhere (constructor or config class)",
                        "owner": _t(cls.child_by_field_name("name"), src)}
        params = method.child_by_field_name("parameters")
        if params is not None and re.search(rf"\b{re.escape(text)}\b", _t(params, src)):
            return {"source": "dynamic", "note": f"the topic is the method parameter `{text}`; see the callers"}
    return {"source": "dynamic", "note": f"could not be read from the code: `{' '.join(text.split())[:80]}`"}


def _site(repo, role, api, info, path, line, mid, nodes, edges):
    name = info.get("key") or f"dynamic@{path}:{line}"
    n = Node("TopicKey", repo, name, path=path, line=line, props={k: v for k, v in info.items() if k != "key"})
    nodes.append(n)
    src = mid or nid("Gap", repo, f"site:{path}:{line}")
    edges.append(Edge("PRODUCES" if role == "produce" else "CONSUMES", src, n.id, repo, path=path, line=line,
                      props={"api": api, **{k: v for k, v in info.items() if k in ("source", "expr", "default", "note")}}))


def _java(repo, root, nodes, edges):
    cfg = sinks()
    by_call = {(s["type"], s["method"]): s for s in cfg["java"]}
    wanted = {}                                          # path -> {line: sink}
    for m in pipeline.STORE.nodes(kind="Method", repo=repo):
        for name, line in m["props"].get("ext") or []:
            typ, _, meth = name.rpartition(".")
            s = by_call.get((typ.rsplit(".", 1)[-1], meth))
            if s:
                wanted.setdefault(m["path"], {})[line] = s
    ann = {a["name"]: a for a in cfg["java_annotations"]}
    types = sorted({s["type"] for s in cfg["java"]})
    for p in root.rglob("*.java"):
        path = p.relative_to(root).as_posix()
        if R.is_test(path):
            continue
        src = p.read_bytes()
        if path not in wanted and not any(f"@{a}".encode() in src for a in ann) \
                and not any(t.encode() in src for t in types):
            continue
        declared = {m.group(2): m.group(1) for m in re.finditer(           # variable or field name -> declared type
            r"\b(%s)(?:<[^>;(]*>)?\s+(\w+)\s*[;=,)]" % "|".join(types), src.decode("utf8", "replace"))}
        consts = {m.group(1): m.group(2) for m in re.finditer(
            r'static\s+final\s+String\s+(\w+)\s*=\s*"([^"]*)"', src.decode("utf8", "replace"))}
        tree = _JAVA.parse(src)
        for cls in _walk(tree.root_node):
            if cls.type != "class_declaration" or cls.child_by_field_name("body") is None:
                continue
            for meth in cls.child_by_field_name("body").children:
                if meth.type not in ("method_declaration", "constructor_declaration"):
                    continue
                mline = meth.child_by_field_name("name").start_point[0] + 1
                mid = pipeline.enclosing(repo, path, mline)
                for mod in meth.children:                # @KafkaListener(topics = ...)
                    if mod.type != "modifiers":
                        continue
                    for a in mod.children:
                        aname = _t(a.child_by_field_name("name"), src).rsplit(".", 1)[-1] if a.type == "annotation" else None
                        if aname in ann:                 # also when written fully qualified
                            spec = ann[aname]
                            args = _t(a.child_by_field_name("arguments"), src)
                            m = re.search(rf"{spec['topic_attr']}\s*=\s*(\{{[^}}]*\}}|\"[^\"]*\"|[\w.]+)", args, re.S)
                            for raw in re.findall(r"\"[^\"]*\"|[\w.]+", m.group(1)) if m else []:
                                info = _key_from_expr(raw) or (
                                    {"key": consts.get(raw.rsplit(".", 1)[-1], raw.strip('"')),
                                     "source": "literal" if raw.startswith('"') else "constant"})
                                _site(repo, spec["role"], f"@{spec['name']}", info, path, mline, mid, nodes, edges)
                for x in _walk(meth):
                    if x.type != "method_invocation":
                        continue
                    line = x.start_point[0] + 1
                    s = wanted.get(path, {}).get(line)
                    if not s:
                        obj = x.child_by_field_name("object")
                        typ = declared.get(_t(obj, src).replace("this.", "")) if obj is not None else None
                        s = by_call.get((typ, _t(x.child_by_field_name("name"), src)))
                    if not s or _t(x.child_by_field_name("name"), src) != s["method"]:
                        continue
                    api = f"{s['type']}.{s['method']}"
                    args = x.child_by_field_name("arguments").named_children
                    if s["topic_arg"] is None or not args:
                        info = {"source": "dynamic", "note": s.get("note", "the topic is not an argument")}
                    else:
                        info = _resolve(args[s["topic_arg"]], src, meth, cls, consts)
                    _site(repo, s["role"], api, info, path, line, mid, nodes, edges)


def _py_key(node, fn) -> dict:
    if isinstance(node, (ast.List, ast.Tuple)) and node.elts:
        node = node.elts[0]
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {"key": node.value, "source": "literal"}
    text = ast.unparse(node)
    if isinstance(node, ast.Name):
        for st in ast.walk(fn):                          # a local: follow its assignment
            if isinstance(st, ast.Assign) and any(isinstance(t, ast.Name) and t.id == node.id for t in st.targets):
                v = ast.unparse(st.value)
                m = re.search(r"(?:getenv|environ\.get|environ)\W+['\"](\w+)['\"]|\[['\"]([\w.\-]+)['\"]\]\s*$|\.(\w+)$", v)
                if m:
                    return {"key": next(g for g in m.groups() if g), "source": "config", "expr": v[:160]}
        args = [a.arg for a in fn.args.args]
        if node.id in args:
            return {"source": "dynamic", "note": f"the topic is the function parameter `{node.id}`; see the callers"}
    if isinstance(node, ast.Attribute):
        return {"key": node.attr, "source": "attribute", "expr": text[:160]}
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
        return {"key": str(node.slice.value), "source": "config", "expr": text[:160]}
    return {"source": "dynamic", "note": f"could not be read from the code: `{text[:80]}`"}


def _python(repo, root, nodes, edges):
    calls = {s["call"]: s for s in sinks()["python"]}
    for p in root.rglob("*.py"):
        path = p.relative_to(root).as_posix()
        if R.is_test(path) or "site-packages" in path:
            continue
        text = p.read_text(errors="replace")
        if not any(c in text for c in calls):
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for x in ast.walk(fn):
                if not isinstance(x, ast.Call):
                    continue
                name = x.func.attr if isinstance(x.func, ast.Attribute) else getattr(x.func, "id", None)
                s = calls.get(name)
                if not s or len(x.args) <= s["topic_arg"]:
                    continue
                if name in ("produce", "subscribe") and not re.search(r"produc|consum|kafka", ast.unparse(x.func), re.I):
                    continue                             # another library's method of the same name
                _site(repo, s["role"], f"{ast.unparse(x.func)[-60:]}", _py_key(x.args[s["topic_arg"]], fn),
                      path, x.lineno, pipeline.enclosing(repo, path, x.lineno), nodes, edges)


def _text(repo, root, nodes, edges):
    for spec in sinks().get("text") or []:
        for ext in spec["files"]:
            for p in root.rglob(f"*.{ext}"):
                path = p.relative_to(root).as_posix()
                if R.is_test(path):
                    continue
                text = p.read_text(errors="replace")
                for m in re.finditer(spec["pattern"], text):
                    raw = m.group(1).strip("'\"")
                    var = re.fullmatch(r"\$\{?(?:this\.)?(\w+)\}?", raw)
                    info = {"key": raw, "source": "literal"}
                    if var:                              # a variable: its one literal assignment in the file
                        vals = set(re.findall(rf"\b{var.group(1)}\s*=\s*['\"]([^'\"]+)['\"]", text))
                        info = ({"key": vals.pop(), "source": "literal", "name": var.group(1)} if len(vals) == 1 else
                                {"source": "dynamic", "note": f"the topic is the script variable `{var.group(1)}`; see what calls the script"})
                    _site(repo, spec["role"], spec["api"], info, path, text.count("\n", 0, m.start()) + 1, None, nodes, edges)


def _ctor(root, keys: dict) -> None:
    """A field topic that the constructor takes as a parameter: read it at the `new Owner(..)` sites."""
    for n in keys.values():
        owner = n.props.get("owner")
        if n.props.get("source") != "field" or not owner or n.props.get("set_from"):
            continue
        found = set()
        for p in root.rglob("*.java"):
            rel = p.relative_to(root).as_posix()
            text = p.read_text(errors="replace")
            if R.is_test(rel) or f"new {owner}(" not in text:
                continue
            for m in re.finditer(rf"new {owner}\(([^;]*)\);", text):
                for arg in (a.strip() for a in m.group(1).split(",")):
                    if not re.search(n.name, arg, re.I):
                        continue
                    init = re.search(rf"\b{re.escape(arg)}\s*=\s*([^;]+);", text) if arg.isidentifier() else None
                    info = _key_from_expr(init.group(1) if init else arg)
                    if info.get("key"):
                        found.add((info["key"], f"{rel}:{text.count(chr(10), 0, m.start()) + 1}"))
        if len({f[0] for f in found}) == 1:
            n.props["set_from"], n.props["set_at"] = sorted(found)[0]


def _set_from(root, keys: dict) -> None:
    """A key that is only a field or property name here (`listenerTopic`) is often filled from a
    config key in another class (`.listenerTopic(config.getAkstCmdQEndpoint())`). One hop of that,
    when the repo has exactly one such assignment, is recorded as `set_from`."""
    want = {n.name: n for n in keys.values() if n.props.get("source") in ("getter", "field") and n.name.isidentifier()}
    if not want:
        return
    found: dict[str, set] = {k: set() for k in want}
    for p in root.rglob("*.java"):
        rel = p.relative_to(root).as_posix()
        if R.is_test(rel):
            continue
        text = p.read_text(errors="replace")
        for k in want:
            if k not in text and k[0].upper() + k[1:] not in text:
                continue
            for m in re.finditer(rf"\.(?:{k}|set{k[0].upper() + k[1:]})\(([^;]{{0,200}}?)\)\s*[;.\n)]", text):
                arg = m.group(1)
                info = _key_from_expr(arg + ")" * max(0, arg.count("(") - arg.count(")")))
                if info.get("key") and info["key"] != k:
                    found[k].add((info["key"], f"{rel}:{text.count(chr(10), 0, m.start()) + 1}"))
    for k, hits in found.items():
        if len({h[0] for h in hits}) == 1:
            key, at = sorted(hits)[0]
            want[k].props["set_from"] = key
            want[k].props["set_at"] = at


@surface("async", after=["calls"])
def async_sites(repo: str):
    root, nodes, edges = R.checkout(repo), [], []
    _java(repo, root, nodes, edges)
    _python(repo, root, nodes, edges)
    _text(repo, root, nodes, edges)
    uniq = {}
    for n in nodes:
        uniq.setdefault(n.id, n)
    _set_from(root, uniq)
    _ctor(root, uniq)
    seen, out = set(), []
    for e in edges:
        k = (e.kind, e.src, e.dst, e.line)
        if k not in seen:
            seen.add(k); out.append(e)
    return list(uniq.values()), out
