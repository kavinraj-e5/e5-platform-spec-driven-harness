"""The edit gate must actually deny. (It did not until 2026-12-06: see plugin/hooks/gate.py.)"""
import json, os, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _gate(kb: Path, target: Path) -> str:
    r = subprocess.run([sys.executable, str(ROOT / "plugin/hooks/gate.py")], capture_output=True, text=True,
                       input=json.dumps({"tool_name": "Edit", "tool_input": {"file_path": str(target)}}),
                       env={**os.environ, "E5_KB_ROOT": str(kb), "E5_TREES": str(kb / "trees")})
    return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] if r.stdout.strip() else "allow"


def _kb(tmp_path: Path) -> Path:
    (tmp_path / "knowledge").mkdir()
    (tmp_path / "tools").mkdir(); (tmp_path / "tools/kb_core.py").write_text("")     # what find_kb() looks for
    (tmp_path / "registry.yaml").write_text("repos:\n  - id: interface\n    language: java\n")
    return tmp_path


def test_denies_platform_and_worktree_edits_without_a_plan(tmp_path):
    kb = _kb(tmp_path)
    assert _gate(kb, kb / "platform/subsystems/core/interface/src/A.java") == "deny"
    assert _gate(kb, kb / "trees/cs-1/interface/src/A.java") == "deny"


def test_allows_the_harness_itself_and_unrelated_files(tmp_path):
    kb = _kb(tmp_path)
    assert _gate(kb, kb / "knowledge/x.md") == "allow"
    assert _gate(kb, tmp_path.parent / "elsewhere.txt") == "allow"


def test_an_approved_plan_unlocks(tmp_path):
    kb = _kb(tmp_path)
    cs = kb / ".e5/changesets/cs-1"; cs.mkdir(parents=True)
    (cs / "plan.md").write_text("---\napproved: false\n---\n")
    assert _gate(kb, kb / "platform/subsystems/core/interface/src/A.java") == "deny"
    (cs / "plan.md").write_text("---\napproved: true\n---\n")
    assert _gate(kb, kb / "platform/subsystems/core/interface/src/A.java") == "allow"
