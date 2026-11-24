"""Static checks that patient input cannot leak out of the clinician app.

What a clinician types must stay in the browser session's memory. These tests
read the app's source code (they do not run it) and fail if someone later adds
one of the common ways data escapes:

* ``st.query_params``: puts values into the page URL (browser history, server logs);
* ``print`` or ``logging``: writes to the server / Actions logs;
* a cached function with parameters: Streamlit's cache is shared by *all*
  users, so caching anything derived from patient input would share it.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_FILES = [ROOT / "streamlit_app.py", *sorted((ROOT / "src" / "travel_triage").glob("*.py"))]


def _trees():
    for path in APP_FILES:
        yield path, ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _name(node) -> str:
    """Dotted name of an attribute chain, e.g. st.query_params."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def test_app_files_exist():
    assert (ROOT / "streamlit_app.py").exists()


def test_no_query_params():
    found = [
        f"{p.name}:{n.lineno}"
        for p, tree in _trees()
        for n in ast.walk(tree)
        if isinstance(n, ast.Attribute) and n.attr in {"query_params", "experimental_set_query_params"}
    ]
    assert not found, f"patient input must not go into the URL: {found}"


def test_no_print_or_logging():
    found = []
    for p, tree in _trees():
        for n in ast.walk(tree):
            if isinstance(n, ast.Call):
                name = _name(n.func)
                if name == "print" or name.startswith(("logging.", "logger.", "log.")):
                    found.append(f"{p.name}:{n.lineno} {name}")
            if isinstance(n, ast.Import | ast.ImportFrom):
                mods = [a.name for a in n.names] + ([n.module] if isinstance(n, ast.ImportFrom) else [])
                if "logging" in mods:
                    found.append(f"{p.name}:{n.lineno} import logging")
    assert not found, f"the app must not log (patient data could end up in logs): {found}"


def test_shared_caches_take_no_input():
    found = []
    for p, tree in _trees():
        for n in ast.walk(tree):
            if not isinstance(n, ast.FunctionDef):
                continue
            decorators = [_name(d.func if isinstance(d, ast.Call) else d) for d in n.decorator_list]
            if any(d.endswith(("cache_data", "cache_resource")) for d in decorators):
                if n.args.args or n.args.kwonlyargs or n.args.vararg or n.args.kwarg:
                    found.append(f"{p.name}:{n.lineno} {n.name}()")
    assert not found, f"shared Streamlit caches must not take arguments (could hold patient data): {found}"
