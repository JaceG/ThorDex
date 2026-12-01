#!/usr/bin/env python3
"""Adds a release's notes to assets/whatsnew.json: tools/whatsnew.py 1.2.0 "one change per line"

The entry goes first (newest first), dated today. An entry already there for that version is replaced where it
stands, so a release can be redone. Lines may start with "- ", "* " or "• "; blank lines are dropped.
Runs its self-check first.
"""
import datetime
import json
import os
import re
import sys
import tempfile

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "whatsnew.json")


def add(path, version, notes, date):
    assert re.fullmatch(r"[0-9]+\.[0-9]{1,2}\.[0-9]{1,2}", version), f"version must look like 1.2.0, not {version!r}"
    lines = [re.sub(r"^[-*•]\s+", "", l.strip()) for l in notes.splitlines()]
    lines = [l for l in lines if l]
    assert lines, "no notes"
    data = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {"releases": []}
    entry = {"version": version, "date": date, "notes": lines}
    old = [i for i, r in enumerate(data["releases"]) if r["version"] == version]
    if old:
        data["releases"][old[0]] = entry
    else:
        data["releases"].insert(0, entry)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write("\n")


def self_check():
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, "whatsnew.json")
        add(p, "1.0.0", "First release\n\n- Add a guide", "2026-12-01")
        add(p, "1.1.0", "• Faster maps", "2026-12-05")
        r = json.load(open(p, encoding="utf-8"))["releases"]
        assert [x["version"] for x in r] == ["1.1.0", "1.0.0"], r
        assert r[1]["notes"] == ["First release", "Add a guide"] and r[0]["notes"] == ["Faster maps"], r
        add(p, "1.0.0", "Redone", "2026-12-06")  # the same version again replaces its entry
        r = json.load(open(p, encoding="utf-8"))["releases"]
        assert [x["version"] for x in r] == ["1.1.0", "1.0.0"] and r[1]["notes"] == ["Redone"] and r[1]["date"] == "2026-12-06", r
        for bad in ("1.2", "v1.2.0", "1.100.0"):
            try:
                add(p, bad, "x", "2026-12-01")
            except AssertionError:
                continue
            raise AssertionError(f"accepted version {bad}")


if __name__ == "__main__":
    self_check()
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    add(PATH, sys.argv[1], sys.argv[2], datetime.date.today().isoformat())
    print(f"{os.path.normpath(PATH)}: added {sys.argv[1]}")
