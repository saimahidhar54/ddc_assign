"""
Turn MARC21 (UTF-8) bulk files into the .jsonl records that build_table.py reads.
Keeps only books that have both an LC subject heading and a DDC number.

  python marc_to_jsonl.py out.jsonl file.utf8.gz [more.utf8.gz ...]
"""
import gzip
import json
import re
import sys

SUBJECT_TAGS = ("600", "610", "611", "630", "650", "651")
SUBDIVISIONS = "vxyz"


def records(stream):
    """Yield raw MARC records; the first 5 bytes of each give its length."""
    while True:
        head = stream.read(5)
        if not head.strip():
            return
        if not head.isdigit():
            raise ValueError("not a MARC record; is the file damaged?")
        body = stream.read(int(head) - 5)
        if len(body) != int(head) - 5:
            raise ValueError("file ends in the middle of a record")
        yield head + body


def fields(raw):
    """(tag, indicators, [(code, value)]) for data fields; (tag, '', text) for control fields."""
    base = int(raw[12:17])
    for i in range(24, base - 1, 12):
        entry = raw[i:i + 12]
        if len(entry) < 12:
            break
        tag = entry[:3].decode("ascii")
        start = base + int(entry[7:12])
        data = raw[start:start + int(entry[3:7]) - 1].decode("utf-8", "replace")
        if tag < "010":
            yield tag, "", data
        else:
            pieces = data.split("\x1f")
            yield tag, pieces[0], [(p[0], p[1:].strip()) for p in pieces[1:] if p]


def clean(text):
    return text.strip().rstrip(" /:;,=").strip()


def heading(tag, subs):
    """'India -- History -- 20th century' from the subfields of a subject field."""
    main, parts = [], []
    for code, value in subs:
        if code in SUBDIVISIONS:
            parts.append(value.rstrip(" .,"))
        elif code.isalpha() and code != "e" and not parts:
            main.append(value)
    name = " ".join(main)
    if tag in ("650", "651"):
        name = name.rstrip(" .,")
    else:
        name = name.rstrip(" ,")
    return "--".join(p for p in [name] + parts if p)


def parse(raw):
    """One book as a dict, or None when it is not a book with both LCSH and DDC."""
    if raw[6:7] not in (b"a", b"t"):                      # language material only
        return None
    book = {"title": "", "author": "", "lcsh": [], "ddc": "", "edition": "", "summary": "",
            "place": "", "publisher": "", "year": "", "language": ""}
    for tag, ind, data in fields(raw):
        if tag == "008":
            year, language = data[7:11], data[35:38]
            book["year"] = year if year.isdigit() else ""
            book["language"] = language if language.isalpha() else ""
            continue
        if not ind:
            continue
        first = {}
        for code, value in data:
            first.setdefault(code, value)
        if tag == "082" and not book["ddc"]:
            number = re.sub(r"[/'’]", "", first.get("a", "")).split()
            if number and re.fullmatch(r"\d{3}(\.\d+)?", number[0]):
                book["ddc"], book["edition"] = number[0], first.get("2", "")
        elif tag == "100" and not book["author"]:
            book["author"] = " ".join(clean(v) if c != "a" else v
                                      for c, v in data if c in "abcqd").rstrip(" ,.")
        elif tag == "245" and not book["title"]:
            title = first.get("a", "")
            skip = int(ind[1]) if len(ind) > 1 and ind[1].isdigit() else 0   # "The ", "A "
            book["title"] = clean(title[skip:]).rstrip(" .")
        elif tag in ("260", "264") and not book["publisher"]:
            book["place"] = clean(first.get("a", "")).strip("[]? ")
            book["publisher"] = clean(first.get("b", "")).strip("[] ")
        elif tag == "520" and not book["summary"]:
            book["summary"] = first.get("a", "")
        elif tag in SUBJECT_TAGS and len(ind) > 1 and ind[1] == "0":         # 0 = LCSH
            text = heading(tag, data)
            if text:
                book["lcsh"].append(text)
    return book if book["ddc"] and book["lcsh"] else None


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    out, files = sys.argv[1], sys.argv[2:]
    total = kept = 0
    with open(out, "w", encoding="utf-8") as f:
        for path in files:
            with gzip.open(path, "rb") as stream:
                for raw in records(stream):
                    total += 1
                    book = parse(raw)
                    if book:
                        kept += 1
                        f.write(json.dumps(book, ensure_ascii=False) + "\n")
            print(f"{path}: {total} records read, {kept} kept so far", flush=True)
    print(f"{kept} of {total} records -> {out}")


if __name__ == "__main__":
    main()
