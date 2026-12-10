#!/usr/bin/env python3
"""Gate: the declared channels agree with the code.

BLOCKING  a channel entry names a key that is at no send or listen site any more (the code
          changed: fix catalog/channels.yaml)
BLOCKING  a repo imports a Kafka library but no send or listen site was extracted from it (a
          new way of sending or listening: add a row to extract2/sinks.yaml)
RATCHET   keys that are in no channel. The known ones are in gates/baseline/channels-unmapped.txt;
          a NEW unmapped key fails, so every new topic gets declared when it appears.

    python3 gates/channels.py            check
    python3 gates/channels.py --accept   record the current unmapped keys as the baseline
"""
from __future__ import annotations
import json, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from harness import repo as R
from harness.store import Store
import yaml

BASE = Path(__file__).parent / "baseline" / "channels-unmapped.txt"


def uncovered(store: Store) -> list[str]:
    marks = yaml.safe_load((R.ROOT / "extract2" / "sinks.yaml").read_text())["imports"]
    out = []
    for repo in sorted(R.registry()):
        root = R.checkout(repo)
        if not root:
            continue
        uses = False
        for ext, ms in (("java", marks["java"]), ("py", marks["python"]), ("groovy", marks.get("text", [])),
                        ("sh", marks.get("text", []))):
            for p in root.rglob(f"*.{ext}"):
                rel = p.relative_to(root).as_posix()
                if R.is_test(rel):
                    continue
                head = p.read_text(errors="replace")[:6000]
                if any(re.search(rf"^\s*(?:import|from)\s+{re.escape(m)}\b", head, re.M) if ext in ("java", "py")
                       else m in head for m in ms):
                    uses = True
                    break
            if uses:
                break
        if uses and not store.q("select 1 from edge where repo=? and kind in ('PRODUCES','CONSUMES') limit 1", repo):
            out.append(repo)
    return out


def main() -> int:
    store = Store(R.DB)
    rep = json.loads((R.GRAPH / "channels-report.json").read_text())
    if "--accept" in sys.argv:
        BASE.parent.mkdir(parents=True, exist_ok=True)
        BASE.write_text("\n".join(rep["unmapped_keys"]) + "\n")
        print(f"recorded {len(rep['unmapped_keys'])} unmapped keys as the baseline")
        return 0
    known = set(BASE.read_text().splitlines()) if BASE.is_file() else set()
    new = [k for k in rep["unmapped_keys"] if k not in known]
    gone = sorted(known - set(rep["unmapped_keys"]) - {""})
    errors = 0
    for s in rep["stale_entries"]:
        print(f"ERROR  {s}"); errors += 1
    for r in uncovered(store):
        print(f"ERROR  {r}: imports a Kafka library but no send or listen site was extracted (extract2/sinks.yaml)"); errors += 1
    for k in new:
        print(f"ERROR  new topic key in no channel: {k}  (declare it in catalog/channels.yaml)"); errors += 1
    print(f"{rep['declared']} channels declared; {len(rep['unmapped_keys'])} keys in no channel "
          f"({len(known & set(rep['unmapped_keys']))} known, {len(new)} new); {rep['dynamic_sites']} sites name "
          f"their topic at run time; {len(gone)} baseline keys are now mapped or gone")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
