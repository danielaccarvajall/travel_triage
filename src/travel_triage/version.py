"""A fingerprint of the app's code and reference data, used as a cache key.

Streamlit keeps cached objects (``st.cache_resource``) across a redeploy when
the server process is not restarted. An object built by the old code (for
example a ``Reference`` without a method the new risk engine calls) would then
be served to the new code and crash. The app compares this fingerprint with the
one its caches were built from, and clears them when the package, its config
files or its data files changed. (The cached loaders take no arguments on
purpose: see tests/test_privacy_guards.py.)
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
ROOT = PACKAGE_DIR.parents[1]
WATCHED = [
    (PACKAGE_DIR, "*.py"),
    (ROOT / "src" / "outbreak_collector", "**/*.py"),
    (PACKAGE_DIR / "locales", "**/*.json"),
    (ROOT / "config", "*"),
    (ROOT / "data", "*.gz"),
    (ROOT / "data", "*.geojson"),
]


def code_version(watched: list[tuple[Path, str]] | None = None) -> str:
    """Short hash of every source, config and data file the app's cached objects are built from."""
    h = hashlib.sha256()
    for folder, pattern in watched or WATCHED:
        for f in sorted(folder.glob(pattern)):
            if f.is_file():
                h.update(f.name.encode())
                h.update(f.read_bytes())
    return h.hexdigest()[:16]


def refresh_if_changed(state: dict, version: str, caches: Iterable) -> bool:
    """Clear ``caches`` if they were built from another version. True if they were cleared.

    ``state`` is a dict that survives reruns (itself cached), holding the version
    the caches were built from. Each cache only needs a ``clear()`` method.
    """
    if state.get("version") == version:
        return False
    for cache in caches:
        cache.clear()
    state["version"] = version
    return True
