#!/usr/bin/env python3
"""Score a harness against the ground truth. Deterministic: no model is involved.

    python3 evals/run.py --harness <root> --adapter v1|v2 [--set held-out] [--out report.json]

Each question's probes are asked through the harness's own query functions (the same ones
its MCP server exposes), and each expected fact is found or not (rules: evals/README.md).
The same questions and the same matcher are used for every harness version; only the
adapter, which maps a probe to that version's tool, differs.
"""
from __future__ import annotations
import argparse, collections, importlib, json, os, re, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEPTH = 6          # how deep a trace probe goes, for every version


def _adapter_v1(root: Path):
    """The 2026-12 harness: tools/kb_nav.py, eight exact-name tools, no search, no impact."""
    sys.path.insert(0, str(root / "tools"))
    nav = importlib.import_module("kb_nav")

    def docs(r: dict) -> list:
        # this version keeps much of what it knows in the pages a result links to, and an
        # agent would open them, so they count as part of the answer
        return [nav.read(d) for d in (r.get("documents") or []) if isinstance(d, str)]

    def trace(arg: str, direction: str = "out") -> list:
        r = nav.trace(arg, depth=DEPTH, direction=direction)
        if r.get("ambiguous"):          # an agent would retry with each repo it was offered
            return [nav.trace(arg, repo=c.split(":")[0], depth=DEPTH, direction=direction)
                    for c in r.get("candidates", [])]
        return [r]

    def ask(tool: str, arg: str) -> list[str]:
        if tool == "component":
            c = nav.component(arg)
            return [c, nav.dependencies(arg)] + docs(c)
        if tool == "trace":
            return trace(arg)
        if tool == "contract":
            c = nav.contract(arg)
            return [c] + docs(c)
        if tool == "flow":
            return [nav.flow(arg)]
        if tool == "impact":            # nearest equivalents: callers of a method, users of a contract
            return trace(arg, "in") + [nav.contract(arg)]
        return []                       # search: this version has no such tool
    return ask


def _adapter_v2(root: Path):
    sys.path.insert(0, str(root))
    nav = importlib.import_module("query.kb_nav")

    def ask(tool: str, arg: str) -> list[str]:
        fn = {"component": nav.component, "trace": nav.trace, "contract": nav.contract,
              "flow": nav.flow, "impact": nav.impact, "search": nav.search}.get(tool)
        if not fn:
            return []

        def pages(call) -> list:        # an agent pages through a long answer; so do we
            out, page = [], None
            for _ in range(int(os.environ.get('E5_EVAL_PAGES', 8))):
                r = call(page)
                out.append(r)
                page = r.get("next_page") if isinstance(r, dict) else None
                if not page:
                    break
            return out
        out = pages(lambda pg: fn(arg, depth=DEPTH, page=pg) if tool in ("trace", "impact") else fn(arg, page=pg))
        if tool in ("component", "contract"):           # and opens the pages an answer links to
            for r in list(out):
                for it in r.get("items") or []:
                    if it.get("section") == "document":
                        out += pages(lambda pg, p=it["path"]: nav.read(p, page=pg))
        return out
    return ask


ADAPTERS = {"v1": _adapter_v1, "v2": _adapter_v2}


def _found(exp: dict, texts: list[str]) -> bool:
    want = [str(s).lower() for s in exp["all"]]
    for t in texts:
        low = t.lower()
        if not all(w in low for w in want):
            continue
        if "near_line" not in exp:
            return True
        n = int(exp["near_line"])
        for m in re.finditer(re.escape(want[0]), low):          # a line number close to the hit
            window = low[max(0, m.start() - 300): m.end() + 300]
            if any(abs(int(x) - n) <= 5 for x in re.findall(r"\b\d{1,5}\b", window)):
                return True
    return False


def load(which: str) -> list[dict]:
    import yaml
    files = [HERE / "held-out.yaml"] if which == "held-out" else sorted((HERE / "ground-truth").glob("*.yaml"))
    qs = []
    for f in files:
        for q in yaml.safe_load(f.read_text()) or []:
            q["_file"] = f.name
            qs.append(q)
    return qs


def run(root: Path, adapter: str, which: str) -> dict:
    ask = ADAPTERS[adapter](root)
    by_cat = collections.defaultdict(lambda: [0, 0])
    by_comp = collections.defaultdict(lambda: [0, 0])
    rows, chars = [], 0
    for q in load(which):
        texts, errors = [], []
        for p in q.get("probes", []):
            try:
                for r in ask(p["tool"], str(p["arg"])):
                    texts.append(json.dumps(r, default=str))
            except Exception as e:                                  # a tool that crashes found nothing
                errors.append(f"{p['tool']}({p['arg']}): {type(e).__name__}: {e}")
        chars += sum(len(t) for t in texts)
        hits = [_found(e, texts) for e in q["expect"]]
        for h in hits:
            for bucket in (by_cat[q["category"]], by_comp[q["component"]]):
                bucket[0] += h
                bucket[1] += 1
        rows.append({"id": q["id"], "category": q["category"], "component": q["component"],
                     "found": sum(hits), "of": len(hits), "errors": errors,
                     "missed": [e["fact"] for e, h in zip(q["expect"], hits) if not h]})
    tot = [sum(v[0] for v in by_cat.values()), sum(v[1] for v in by_cat.values())]
    return {"harness": str(root), "adapter": adapter, "set": which, "questions": len(rows),
            "facts_found": tot[0], "facts_total": tot[1],
            "approx_tokens_returned": chars // 4,
            "by_category": dict(sorted(by_cat.items())), "by_component": dict(sorted(by_comp.items())),
            "rows": rows}


def table(rep: dict) -> str:
    pct = lambda a, b: f"{a}/{b} ({100 * a // b if b else 0}%)"
    out = [f"{rep['adapter']} on `{rep['set']}`: {pct(rep['facts_found'], rep['facts_total'])} facts, "
           f"{rep['questions']} questions, ~{rep['approx_tokens_returned']:,} tokens returned", ""]
    for title, d in (("category", rep["by_category"]), ("component", rep["by_component"])):
        out += [f"| {title} | found |", "|---|---|"] + [f"| {k} | {pct(*v)} |" for k, v in d.items()] + [""]
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--harness", required=True)
    ap.add_argument("--adapter", choices=sorted(ADAPTERS), required=True)
    ap.add_argument("--set", default="ground-truth", choices=["ground-truth", "held-out"])
    ap.add_argument("--out")
    a = ap.parse_args()
    rep = run(Path(a.harness).resolve(), a.adapter, a.set)
    if a.out:
        Path(a.out).write_text(json.dumps(rep, indent=1))
    print(table(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
