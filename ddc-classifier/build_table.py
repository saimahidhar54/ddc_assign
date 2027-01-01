"""
Build data/learned.txt: which DDC number do libraries give to each LCSH heading?
Plain counting, no AI.

  python build_table.py records.jsonl my_catalogue.csv

Input: .jsonl, .json or .csv files with an LCSH column (lcsh / subjects) and a ddc column.
All files must be given each time; the table is rebuilt from scratch.
--exclude FILE leaves out the books in FILE (used to keep test books unseen).
"""
import argparse
import csv
import json
import re
from collections import defaultdict
from pathlib import Path

from ddc_classifier import DATA, Tables, clean_record, norm, split_headings, split_parts

LITERARY = {"fiction", "juvenile fiction", "fictional works", "poetry", "juvenile poetry",
            "drama", "juvenile drama", "comic books strips etc"}


def load(path):
    text = Path(path).read_text(encoding="utf-8-sig")
    if str(path).lower().endswith(".jsonl"):
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    if str(path).lower().endswith(".json"):
        return json.loads(text)
    return list(csv.DictReader(text.splitlines(keepends=True)))


def identity(record):
    r = clean_record(record)
    return norm(r["title"]) + "/" + " ".join(norm(r["author"]).split()[:1])


def ddc_digits(record):
    value = next((v for k, v in record.items() if norm(k) in ("ddc", "dewey", "ddc number")), "")
    m = re.match(r"\d{3}(\.\d+)?", re.sub(r"[/'’]", "", str(value or "")).strip())
    return m[0].replace(".", "") if m else None


def weight(record):
    """Old DDC editions used numbers that have since moved, so they count for less."""
    if "edition" not in record:
        return 1.0
    m = re.match(r"\d+", str(record["edition"]))
    return 1.0 if m and int(m[0]) >= 19 else 0.3


def agreed(votes):
    """Longest number that at least half of the votes share. {'616994': 3, '6169': 1}"""
    total, prefix = sum(votes.values()), ""
    while True:
        nexts = defaultdict(float)
        for digits, w in votes.items():
            if digits.startswith(prefix) and len(digits) > len(prefix):
                nexts[digits[len(prefix)]] += w
        if not nexts:
            break
        digit, support = max(nexts.items(), key=lambda x: x[1])
        if support < total / 2:
            break
        prefix += digit
    if len(prefix) < 3:
        return None
    prefix = prefix[:3] + prefix[3:].rstrip("0")
    return prefix, sum(w for d, w in votes.items() if d.startswith(prefix)), total


def learn(records):
    t = Tables(learned=False)
    full, main = defaultdict(lambda: defaultdict(float)), defaultdict(lambda: defaultdict(float))
    for r in records:
        digits, headings = ddc_digits(r), split_headings(clean_record(r)["lcsh"])
        if not digits or not headings:
            continue
        parsed = [split_parts(h) for h in headings]
        parsed = [p for p in parsed if p]
        if any(norm(s) in LITERARY for p in parsed for s in p[1:]):
            continue                                   # a novel about dogs says nothing about 636.7
        for i, parts in enumerate(parsed):
            w = weight(r) * (1.0 if i == 0 else 0.25)  # the first heading matches the number best
            if len(parts) > 1 and i == 0:
                full["--".join(norm(p) for p in parts)][digits] += w
            if t.area(parts[0]):
                continue
            base = digits
            for area in filter(None, (t.area(p) for p in parts[1:])):
                for ending in ("09" + area, "9" + area):
                    if base.endswith(ending) and len(base) - len(ending) >= 2:
                        base = base[:-len(ending)].ljust(3, "0")
                        break
            main[norm(parts[0])][base] += w
    return full, main


def write(records, path):
    full, main = learn(records)
    count = 0
    with open(path, "w", encoding="utf-8") as f:
        f.write("# Made by build_table.py - do not edit; put corrections in subjects.txt\n"
                "# kind | heading | DDC digits | votes for it | all votes\n")
        for kind, table in (("full", full), ("main", main)):
            for key in sorted(table):
                result = agreed(table[key])
                if key and result:
                    f.write(f"{kind}|{key}|{result[0]}|{result[1]:.2f}|{result[2]:.2f}\n")
                    count += 1
    return count


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("files", nargs="+")
    p.add_argument("--exclude", action="append", default=[])
    p.add_argument("--out", default=str(DATA / "learned.txt"))
    a = p.parse_args()
    banned = {identity(r) for f in a.exclude for r in load(f)}
    unique = {}
    for f in a.files:
        for r in load(f):
            key = identity(r)
            if key not in banned:
                unique[key, str(ddc_digits(r))] = r
    print(f"{len(unique)} books -> {write(unique.values(), a.out)} headings -> {a.out}")


if __name__ == "__main__":
    main()
