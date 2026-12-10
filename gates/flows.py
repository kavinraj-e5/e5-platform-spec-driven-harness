#!/usr/bin/env python3
"""Gate: every authored flow hop still shows in the code, and every routing row has its ends.

BLOCKING  a hop's evidence line is in a method that no longer shows the hop's token
          (fix knowledge/flows/task-flows.yaml)
REPORT    a routing row whose fbName or task type has no extracted handler (set at run time,
          or a dispatch style extract2/tasks.py does not read yet)

    python3 gates/flows.py
"""
from __future__ import annotations
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from query import kb_nav as N
from harness.model import nid


def main() -> int:
    flows, rows = N._flow_files()
    stale = sorted({f"{f['name']}: {x}" for f in flows for x in N._authored(f["name"])[2]})
    hops = sum("verified" in s for f in flows for s in N._authored(f["name"])[1])
    handled = lambda v: bool(v and N.store().q("select 1 from edge where kind='HANDLES_TASK' and dst=?", nid("TaskType", "", v)))
    unseen = sorted(t for t, r in rows.items() if not any(map(handled, (r.get("fb_name"), r.get("task_type"), t))))
    print(f"flows: {hops} hops checked, {len(stale)} stale; routing rows: {len(rows)}, "
          f"{len(unseen)} with no extracted handler")
    for s in stale:
        print("  STALE", s)
    for t in unseen:
        print("  no handler extracted:", t)
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
