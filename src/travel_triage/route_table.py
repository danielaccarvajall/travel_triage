"""The travel table on the intake form: how each row is stored, read and kept consistent.

The table is a ``st.data_editor``. Two of its columns are drop-down lists whose answer
depends on another column, and an empty cell would show as a grey "None". So every
cell always holds a real choice:

* ``kind`` (Type): "choose" until the clinician picks "stay" or "transit". It is
  required, so a row left on "choose" blocks the assessment.
* ``left_airport``: "na" (not applicable) on a stay, "ask" on a transit that has no
  answer yet (required), or "yes" / "no".

``normalise`` puts a row back in line when its Type changes, for example a stay turned
into a transit now asks "Left the airport?". Keeping this logic here, outside
Streamlit, lets the tests check it directly.
"""

from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from .patient import Stop, StopKind
from .places import PlaceOption

ROUTE_COLUMNS = ["country", "place", "kind", "arrived", "left", "left_airport"]

KIND_UNSET = "choose"
KIND_OPTIONS = [KIND_UNSET, StopKind.STAY.value, StopKind.TRANSIT.value]
AIRPORT_NA = "na"  # a stay: the question does not apply
AIRPORT_ASK = "ask"  # a transit with no answer yet
AIRPORT_OPTIONS = [AIRPORT_NA, AIRPORT_ASK, "yes", "no"]


def empty_route() -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series(dtype="object") for c in ROUTE_COLUMNS})


def _blank(value) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and pd.isna(value):
        return True
    if value is pd.NaT:
        return True
    return isinstance(value, str) and not value.strip()


def as_date(value) -> date | None:
    """A table cell as a date: the editor hands back dates, timestamps or ISO text."""
    if _blank(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.date()
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def parse_kind(value) -> StopKind | None:
    """The Type cell: None while the clinician has not chosen stay or transit."""
    try:
        return StopKind(value)
    except ValueError:
        return None


def parse_left_airport(value) -> bool | None:
    """The "Left airport?" cell: True, False, or None when not answered (or not a transit)."""
    return {"yes": True, "no": False}.get(value if isinstance(value, str) else "")


def airport_cell(kind, value) -> str:
    """What the "Left airport?" cell should hold for a row of this Type."""
    answer = value if value in ("yes", "no") else None
    if kind == StopKind.TRANSIT.value:
        return answer or AIRPORT_ASK
    if kind == StopKind.STAY.value:
        return AIRPORT_NA
    # Type not chosen yet: keep an answer already given, else nothing to ask so far.
    return answer or (value if value in AIRPORT_OPTIONS else AIRPORT_NA)


def row_from_stop(stop: Stop) -> dict:
    return {
        "country": stop.country_code,
        "place": stop.place,
        "kind": stop.kind.value,
        "arrived": stop.arrived,
        "left": stop.left,
        "left_airport": airport_cell(stop.kind.value, {True: "yes", False: "no"}.get(stop.left_airport)),
    }


def table_from_stops(stops: list[Stop]) -> pd.DataFrame:
    rows = [row_from_stop(s) for s in stops]
    return pd.DataFrame(rows, columns=ROUTE_COLUMNS) if rows else empty_route()


def _is_empty_row(row: dict) -> bool:
    return all(_blank(row.get(c)) for c in ("country", "place", "arrived", "left"))


def normalise(table: pd.DataFrame) -> pd.DataFrame:
    """Every row with a real choice in Type and "Left airport?" (never an empty cell)."""
    rows = []
    for _, r in table.iterrows():
        row = {c: r.get(c) for c in ROUTE_COLUMNS}
        kind = row["kind"] if row["kind"] in KIND_OPTIONS else KIND_UNSET
        rows.append(
            {
                "country": None if _blank(row["country"]) else row["country"],
                "place": "" if _blank(row["place"]) else str(row["place"]),
                "kind": kind,
                "arrived": as_date(row["arrived"]),
                "left": as_date(row["left"]),
                "left_airport": airport_cell(kind, row["left_airport"]),
            }
        )
    return pd.DataFrame(rows, columns=ROUTE_COLUMNS) if rows else empty_route()


def apply_editor_changes(table: pd.DataFrame, changes: dict | None) -> pd.DataFrame:
    """The table as the clinician sees it: ``table`` plus the edits the data editor holds.

    Streamlit keeps a data editor's edits as {"edited_rows", "added_rows", "deleted_rows"}
    in session state, under the editor's key. Reading them before the editor is drawn lets
    the app fix a row (``normalise``) or add one (quick place search) without losing an edit.
    """
    df = table.reset_index(drop=True).copy()
    if not changes:
        return df
    for position, edits in (changes.get("edited_rows") or {}).items():
        for column, value in edits.items():
            if column in df.columns:
                df.at[int(position), column] = value
    added = [
        {c: row.get(c) for c in ROUTE_COLUMNS}
        for row in changes.get("added_rows") or []
        if not _is_empty_row(row) or any(not _blank(row.get(c)) for c in ("kind", "left_airport"))
    ]
    deleted = {int(i) for i in changes.get("deleted_rows") or []}
    if deleted:
        df = df.drop(index=[i for i in deleted if i in df.index]).reset_index(drop=True)
    if added:
        df = pd.concat([df, pd.DataFrame(added, columns=ROUTE_COLUMNS)], ignore_index=True)
    return df


def append_place(table: pd.DataFrame, option: PlaceOption) -> pd.DataFrame:
    """Add a row for a place chosen in the quick search. Type and dates are left to the clinician."""
    row = {
        "country": option.country_code,
        "place": option.place,
        "kind": KIND_UNSET,
        "arrived": None,
        "left": None,
        "left_airport": AIRPORT_NA,
    }
    base = table.reset_index(drop=True)
    new = pd.DataFrame([row], columns=ROUTE_COLUMNS)
    return pd.concat([base, new], ignore_index=True) if len(base) else new


def needs_fix(table: pd.DataFrame) -> bool:
    """True when a Type or "Left airport?" cell does not match what ``normalise`` would put there.

    Only these two columns count: a date typed as text is read fine as it is, and reloading
    the editor for it would only move the clinician's cursor.
    """
    fixed = normalise(table)
    for column in ("kind", "left_airport"):
        before = [None if _blank(v) else v for v in table.get(column, pd.Series(dtype=object)).tolist()]
        if before != fixed[column].tolist():
            return True
    return False
