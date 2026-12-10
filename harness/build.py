#!/usr/bin/env python3
"""Build the graph: extract every surface of every repo, link across repos, index for search.

    python3 -m harness.build [--force] [--repo R ...] [--surface S ...]

A repo and surface whose commit did not move is skipped. One failing extractor is recorded
and the rest go on; the exit code is 1 if anything failed.
"""
from __future__ import annotations
import argparse, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))      # also runnable as a script (./e5 sync)
from harness import repo as R, pipeline, link, search, semantic
from harness.store import Store
import extract2.code, extract2.sites, extract2.files, extract2.async_sites, extract2.data, extract2.tasks  # noqa: F401 (register surfaces)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--repo", action="append")
    ap.add_argument("--surface", action="append")
    a = ap.parse_args(argv)
    t = time.time()
    store = Store(R.DB)
    s = pipeline.run(store, a.repo, a.surface, a.force)
    ln = link.run(store)
    n = search.build(store)
    emb = "not installed (tools/requirements-search.txt); search is lexical"
    if semantic.installed():                            # optional tier; only changed rows are embedded
        try:
            emb = f"{semantic.build(store)} rows embedded"
        except Exception as e:                          # e.g. no network for the first model download
            emb = f"skipped ({type(e).__name__}: {str(e)[:80]}); search is lexical"
    print(f"extract: {s['ok']} ok, {s['skipped']} unchanged, {len(s['failed'])} failed | link: {ln} | "
          f"search: {n} rows | meaning search: {emb} | {time.time() - t:.0f}s")
    for f in s["failed"]:
        print("  FAILED", *f)
    return 1 if s["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
