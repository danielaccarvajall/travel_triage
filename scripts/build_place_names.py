"""Build the offline GeoNames alias index for the shipped places snapshot.

Download cities1000.zip, admin1CodesASCII.txt and alternateNamesV2.zip from
https://download.geonames.org/export/dump/ into the supplied directory.
Only records that can be joined to the snapshot are included (CC BY 4.0).
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

DATA = Path(__file__).resolve().parents[1] / "data"
LANGUAGES = {"en", "es", "fr", "de", "it", "pl", "zh", "ar", "hi"}


def archive_rows(path, member):
    with ZipFile(path) as archive, archive.open(member) as file:
        yield from csv.reader(
            io.TextIOWrapper(file, encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE
        )


def build(source: Path) -> None:
    with gzip.open(DATA / "places.csv.gz", "rt", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    cities = {
        (r["country_code"], r["name"], round(float(r["lat"]), 4), round(float(r["lon"]), 4)): i
        for i, r in enumerate(rows)
        if r["kind"] == "city"
    }
    regions = {(r["country_code"], r["name"]): i for i, r in enumerate(rows) if r["kind"] == "admin1"}
    ids = {}
    for c in archive_rows(source / "cities1000.zip", "cities1000.txt"):
        index = cities.get((c[8], c[1], round(float(c[4]), 4), round(float(c[5]), 4)))
        if index is not None:
            ids[c[0]] = index
    with (source / "admin1CodesASCII.txt").open(encoding="utf-8") as file:
        for code, name, _, geoname_id in csv.reader(file, delimiter="\t", quoting=csv.QUOTE_NONE):
            index = regions.get((code.split(".")[0], name))
            if index is not None:
                ids[geoname_id] = index

    names = defaultdict(set)
    for row in archive_rows(source / "alternateNamesV2.zip", "alternateNamesV2.txt"):
        _, geoname_id, language, name, preferred, _short, _colloquial, historic, *_ = row
        index = ids.get(geoname_id)
        lang = language.lower().split("-")[0]
        if index is None or lang not in LANGUAGES or historic == "1" or not name.strip():
            continue
        if name not in {rows[index]["name"], rows[index]["ascii_name"]}:
            names[index].add((lang, name, preferred == "1"))
    # Include the snapshot checksum so updates cannot silently attach aliases to another place.
    payload = {
        "snapshot": sha256((DATA / "places.csv.gz").read_bytes()).hexdigest(),
        "names": {index: sorted(items) for index, items in sorted(names.items())},
    }
    (DATA / "place_names.json.gz").write_bytes(
        gzip.compress(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0)
    )
    print(f"{len(ids):,} linked places, {sum(map(len, names.values())):,} aliases")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    build(parser.parse_args().source)
