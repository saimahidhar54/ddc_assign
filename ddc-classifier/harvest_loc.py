"""
Download catalogue records (LCSH + DDC) from the public Library of Congress catalogue.

  python harvest_loc.py records.jsonl            uses the built-in list of title words
  python harvest_loc.py records.jsonl tiger jazz only these title words

Needs internet. One slow request at a time: the server blocks heavy use. Safe to stop and
re-run: finished requests are remembered in records.jsonl.done
"""
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

URL = "http://lx2.loc.gov:210/lcdb?"
M = "{http://www.loc.gov/mods/v3}"
PAUSE = 6                        # seconds between requests
STARTS = (1, 901)
WORDS = """history introduction india education science art music economics law politics philosophy
religion health medicine nursing engineering computer programming data mathematics physics chemistry
biology animals plants birds food cooking garden sports football travel cities architecture design
painting photography film theatre poetry novel literature language english grammar children family
women men psychology mind social society culture war peace army navy business management marketing
finance money accounting trade industry labor energy environment climate ocean rivers earth space
stars weather farming forest dogs horses cats fishing cars aircraft railroads ships communication
media television radio internet security crime police prison justice rights government democracy
elections international africa asia europe china japan france germany russia britain america
california texas canada australia mexico jewish christian bible islam buddhism hindu church theology
ethics logic death love marriage parenting teaching learning school university reading writing
library museum folklore fairy dance crafts sewing fashion houses furniture games chess cancer heart
brain nutrition exercise drugs diseases surgery dental genetics evolution cells bacteria insects
statistics algebra geometry calculus electronics robots materials water soil minerals dinosaurs
biography letters memoirs leadership success careers investment taxation insurance property""".split()


def parse(xml):
    for m in ET.fromstring(xml).iter(M + "mods"):
        ddc = [c for c in m.findall(M + "classification") if c.get("authority") == "ddc" and c.text]
        headings = []
        for s in m.findall(M + "subject"):
            if s.get("authority") != "lcsh":
                continue
            parts = []
            for e in s:
                tag = e.tag.replace(M, "")
                if tag == "name":
                    parts.append(" ".join((n.text or "").strip() for n in e.findall(M + "namePart")))
                elif tag in ("topic", "geographic", "temporal", "genre") and e.text:
                    parts.append(e.text)
                elif tag == "titleInfo":
                    parts.append(" ".join(x.text or "" for x in e))
            if parts:
                headings.append("--".join(parts))
        if not ddc or not headings:
            continue
        number = re.sub(r"[/'’]", "", ddc[0].text).split()
        if not number or not re.fullmatch(r"\d{3}(\.\d+)?", number[0]):
            continue
        name = m.find(M + "name")
        first = lambda path: next((x.text for x in m.iterfind(path) if x.text), "")
        yield {
            "title": first(f"{M}titleInfo/{M}title"),
            "author": " ".join(x.text or "" for x in name.findall(M + "namePart"))
                      if name is not None else "",
            "lcsh": headings, "ddc": number[0], "edition": ddc[0].get("edition") or "",
            "summary": first(M + "abstract"),
            "place": next((x.text for x in m.iter(M + "placeTerm")
                           if x.get("type") == "text" and x.text), ""),
            "year": first(f"{M}originInfo/{M}dateIssued"),
            "language": first(f"{M}language/{M}languageTerm"),
        }


def fetch(word, start):
    query = urllib.parse.urlencode({
        "version": "1.1", "operation": "searchRetrieve", "query": f"dc.title={word}",
        "startRecord": start, "maximumRecords": 100, "recordSchema": "mods"})
    with urllib.request.urlopen(URL + query, timeout=60) as r:
        return list(parse(r.read()))


def main():
    out = Path(sys.argv[1])
    done_file = Path(str(out) + ".done")
    done = set(done_file.read_text().split()) if done_file.exists() else set()
    jobs = [(w, s) for s in STARTS for w in (sys.argv[2:] or WORDS) if f"{w}:{s}" not in done]
    total = failures = in_a_row = 0
    with open(out, "a", encoding="utf-8") as f, open(done_file, "a") as d:
        for n, (word, start) in enumerate(jobs, 1):
            try:
                records = fetch(word, start)
                in_a_row = 0
            except Exception as error:
                failures += 1
                in_a_row += 1
                print(f"  {word}:{start} failed: {error!r}"[:150])
                if in_a_row == 3:
                    print("The server is refusing requests. Stopping; try again another day.")
                    break
                time.sleep(60)
                continue
            for r in records:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()
            d.write(f"{word}:{start}\n")
            d.flush()
            total += len(records)
            if n % 20 == 0:
                print(f"  {n}/{len(jobs)} requests, {total} records", flush=True)
            time.sleep(PAUSE)
    print(f"{total} records, {failures} failed requests -> {out}")


if __name__ == "__main__":
    main()
