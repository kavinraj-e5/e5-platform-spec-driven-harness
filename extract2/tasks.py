"""Who sends and who handles each task, by the task's type, name and command.

Anchored on the task envelope's own accessors (extract2/sinks.yaml, `tasks`), not on any
service's style: a constant reaching a setter is a send, a constant compared with a getter is
a handle. The join between a sender and a handler is the value itself.
"""
from __future__ import annotations
import ast, re
from pathlib import Path
import yaml
from harness import repo as R, pipeline
from harness.model import Node, Edge, nid
from harness.pipeline import surface
from extract2.sites import _JAVA, _t, _walk, _java_constants, _py_constants, py_sources, UPPER

_CFG = yaml.safe_load((Path(__file__).parent / "sinks.yaml").read_text())["tasks"]
SET = {m: f for f, ms in _CFG["set"].items() for m in ms}
GET = {m: f for f, ms in _CFG["get"].items() for m in ms}
_GETCALL = re.compile(r"\b(%s)\s*\(\s*\)" % "|".join(m for m in GET if m.startswith("get")))
_PYGET = re.compile(r"(?:^|[.\[\"'_])(%s)(?:\(\))?[\"'\]]*$" % "|".join(GET))


def _getter(text: str):
    """The task field an expression reads: a getter call, or a variable named like the field."""
    g = _GETCALL.findall(text)
    return GET[g[-1]] if g else GET.get(text.strip("() "))


def _value(n, src, consts, cname):
    """The constant an expression is, or None: a literal, a static final, or an enum member."""
    while n.type == "parenthesized_expression":
        n = n.named_children[0]
    if n.type == "string_literal":
        return _t(n, src)[1:-1]
    txt = _t(n, src)
    if n.type == "method_invocation" and txt.endswith(".name()"):                  # TaskType.E5_WF_MANAGER.name()
        return _value(n.child_by_field_name("object"), src, consts, cname)
    if n.type == "field_access":
        owner, fld = txt.rsplit(".", 1)
        owner = owner.rsplit(".", 1)[-1]
        if f"{owner}.{fld}" in consts:
            return consts[f"{owner}.{fld}"]
        return fld if owner[:1].isupper() and owner.isidentifier() else None       # Command.TaskComplete
    if n.type == "identifier" and (UPPER.match(txt) or txt[:1].isupper()):
        return consts.get(f"{cname}.{txt}", consts.get(txt, txt if not UPPER.match(txt) else None))
    return None


def _param(x, name, src):
    """(method name, index) when `name` is a parameter of the method holding node x."""
    while x is not None and x.type != "method_declaration":
        x = x.parent
    if x is None:
        return None
    ps = [_t(p.child_by_field_name("name"), src) for p in x.child_by_field_name("parameters").named_children
          if p.child_by_field_name("name") is not None]
    return (_t(x.child_by_field_name("name"), src), ps.index(name)) if name in ps else None


def _java_file(repo, path, src, consts, out, passed):
    tree = _JAVA.parse(src)
    cname = Path(path).stem

    def emit(kind, field, value, node, expr=""):
        ln = node.start_point[0] + 1
        mid = pipeline.enclosing(repo, path, ln)
        if mid:
            out.append((kind, mid, field, value, path, ln, expr))

    for x in _walk(tree.root_node):
        if x.type == "method_invocation":
            nm = _t(x.child_by_field_name("name"), src)
            args = x.child_by_field_name("arguments")
            obj = x.child_by_field_name("object")
            a = args.named_children if args is not None else []
            if nm in SET and len(a) == 1 and obj is not None:
                v = _value(a[0], src, consts, cname)
                expr = _t(a[0], src)
                if v is None and a[0].type == "identifier" and _param(x, expr, src):
                    passed[_param(x, expr, src)] = SET[nm]      # set from a parameter: the callers name the value
                elif v is not None or (nm.startswith("set") and not re.search(r"\.(get|is)\w+\(\)", expr)):
                    emit("SENDS_TASK", SET[nm], v, x, expr[:80])    # a copy from another object's getter is no send
            elif nm == "put" and len(a) == 2 and a[0].type == "string_literal" and _t(a[0], src)[1:-1] in GET:
                v = _value(a[1], src, consts, cname)            # a payload map: put("fbName", X)
                if v is not None:
                    emit("SENDS_TASK", GET[_t(a[0], src)[1:-1]], v, x)
            elif nm in ("equals", "equalsIgnoreCase") and len(a) == 1 and obj is not None:
                for getter, other in ((obj, a[0]), (a[0], obj)):
                    g = _getter(_t(getter, src))
                    v = _value(other, src, consts, cname)
                    if g and v is not None:
                        emit("HANDLES_TASK", g, v, x)
        elif x.type == "binary_expression" and _t(x.child_by_field_name("operator"), src) in ("==", "!="):
            l, r = x.child_by_field_name("left"), x.child_by_field_name("right")
            for getter, other in ((l, r), (r, l)):
                g = _getter(_t(getter, src))
                v = _value(other, src, consts, cname)
                if g and v is not None:
                    emit("HANDLES_TASK", g, v, x)
        elif x.type in ("switch_expression", "switch_statement"):
            g = _getter(_t(x.child_by_field_name("condition"), src))
            if not g:
                continue
            for lab in _walk(x.child_by_field_name("body")):
                if lab.type == "switch_label":
                    for c in lab.named_children:
                        v = _value(c, src, consts, cname)
                        if v is not None:
                            emit("HANDLES_TASK", g, v, lab)


def _py_file(repo, path, text, out, shared):
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return
    consts = {**shared, **{t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign)
              and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)
              for t in n.targets if isinstance(t, ast.Name)}}

    def val(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            return n.value
        if isinstance(n, ast.Name) and UPPER.match(n.id):
            return consts.get(n.id, n.id)
        if isinstance(n, ast.Attribute) and (UPPER.match(n.attr) or ast.unparse(n.value)[:1].isupper()):
            return consts.get(n.attr, n.attr)                                       # constants.X, Command.TaskComplete
        return None

    def emit(kind, field, value, n, expr=""):
        mid = pipeline.enclosing(repo, path, n.lineno)
        if mid:
            out.append((kind, mid, field, value, path, n.lineno, expr))

    for x in ast.walk(tree):
        if isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and x.func.attr in SET \
                and x.func.attr.startswith("set") and len(x.args) == 1:
            emit("SENDS_TASK", SET[x.func.attr], val(x.args[0]), x, ast.unparse(x.args[0])[:80])
        elif isinstance(x, ast.Dict):                   # a payload built as a dict: {"taskType": X}
            for k, v in zip(x.keys, x.values):
                if isinstance(k, ast.Constant) and k.value in GET and val(v) is not None:
                    emit("SENDS_TASK", GET[k.value], val(v), x)
        elif isinstance(x, ast.Compare) and len(x.comparators) == 1 and isinstance(x.ops[0], (ast.Eq, ast.NotEq, ast.In)):
            for getter, other in ((x.left, x.comparators[0]), (x.comparators[0], x.left)):
                g = _PYGET.search(ast.unparse(getter))
                vals = [val(e) for e in other.elts] if isinstance(other, (ast.Tuple, ast.List, ast.Set)) else [val(other)]
                for v in vals:
                    if g and v is not None:
                        emit("HANDLES_TASK", GET[g.group(1)], v, x)


@surface("tasks", after=["calls"])
def tasks(repo: str):
    root = R.checkout(repo)
    out = []
    java = [(p.relative_to(root).as_posix(), p.read_bytes()) for p in root.rglob("*.java")
            if not R.is_test(p.relative_to(root).as_posix()) and "/build/" not in p.as_posix()]
    consts = _java_constants(java)
    passed = {}
    for path, src in java:
        if b"ask" in src or b"ommand" in src or b"bName" in src:
            _java_file(repo, path, src, consts, out, passed)
    # ponytail: a value handed on through parameters is followed by method name and argument
    # position inside the repo, at most three methods deep; overloads with the same name merge.
    trees = {path: _JAVA.parse(src) for path, src in java
             if passed and any(n.encode() in src for n, _ in passed)} if passed else {}
    for _ in range(3):
        new = {}
        for path, src in java:
            if path not in trees:
                continue
            cname = Path(path).stem
            for x in _walk(trees[path].root_node):
                if x.type != "method_invocation":
                    continue
                nm, args = _t(x.child_by_field_name("name"), src), x.child_by_field_name("arguments").named_children
                for (mn, i), field in passed.items():
                    if mn != nm or i >= len(args):
                        continue
                    v, ln = _value(args[i], src, consts, cname), args[i].start_point[0] + 1
                    mid = pipeline.enclosing(repo, path, ln)
                    if v is not None and mid:
                        out.append(("SENDS_TASK", mid, field, v, path, ln, f"via {mn}()"))
                    elif args[i].type == "identifier" and _param(x, _t(args[i], src), src):
                        new[_param(x, _t(args[i], src), src)] = field
        new = {k: v for k, v in new.items() if k not in passed}
        if not new:
            break
        passed.update(new)
        trees.update({path: _JAVA.parse(src) for path, src in java
                      if path not in trees and any(n.encode() in src for n, _ in new)})
    py = py_sources(root)
    shared = _py_constants([t for _, t in py])
    for path, text in py:
        _py_file(repo, path, text, out, shared)
    edges, seen = [], set()
    for kind, mid, field, value, path, ln, expr in out:
        name = value if value is not None else "dynamic"
        key = (kind, mid, field, name)
        if key in seen:
            continue
        seen.add(key)
        edges.append(Edge(kind, mid, nid("TaskType", "", name), repo, path=path, line=ln,
                          props={"field": field, **({"expr": expr} if value is None or expr.startswith("via ") else {})}))
    return [], edges      # the TaskType nodes are made by link, once each
