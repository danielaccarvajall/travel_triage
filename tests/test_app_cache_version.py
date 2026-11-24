"""A redeploy must not serve cached objects built by older code (AttributeError seen in production)."""

from __future__ import annotations

import ast
from pathlib import Path

from travel_triage.version import code_version, refresh_if_changed

APP = Path(__file__).resolve().parents[1] / "streamlit_app.py"


def test_fingerprint_changes_when_a_file_changes(tmp_path):
    (tmp_path / "rules.py").write_text("x = 1\n")
    (tmp_path / "local_areas.toml").write_text("[a]\n")
    watched = [(tmp_path, "*.py"), (tmp_path, "*.toml")]
    before = code_version(watched)
    assert code_version(watched) == before  # stable while nothing changes
    (tmp_path / "rules.py").write_text("x = 2\n")
    assert code_version(watched) != before
    after_code = code_version(watched)
    (tmp_path / "local_areas.toml").write_text("[b]\n")
    assert code_version(watched) != after_code


def test_fingerprint_covers_the_package_and_config():
    assert len(code_version()) == 16


class _Cache:
    def __init__(self):
        self.cleared = 0

    def clear(self):
        self.cleared += 1


def test_caches_are_cleared_once_after_a_redeploy():
    state, ref, gaz = {"version": "old"}, _Cache(), _Cache()
    assert refresh_if_changed(state, "new", [ref, gaz])
    assert ref.cleared == gaz.cleared == 1
    assert not refresh_if_changed(state, "new", [ref, gaz])  # same code: caches kept
    assert ref.cleared == 1


def test_app_refreshes_every_cache_before_using_it():
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    cached = set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            for d in node.decorator_list:
                target = d.func if isinstance(d, ast.Call) else d
                if isinstance(target, ast.Attribute) and target.attr in ("cache_resource", "cache_data"):
                    cached.add(node.name)
    refresh = next(
        n
        for n in tree.body
        if isinstance(n, ast.Expr)
        and isinstance(n.value, ast.Call)
        and getattr(n.value.func, "id", "") == "refresh_if_changed"
    )
    cleared = {e.id for e in refresh.value.args[2].elts}
    assert cached - {"cache_state"} == cleared
    first_use = min(
        n.lineno for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") in cleared
    )
    assert refresh.lineno < first_use
