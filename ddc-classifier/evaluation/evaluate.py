"""Score the classifier against DDC numbers given by real cataloguers.

  python evaluation/evaluate.py            totals only
  python evaluation/evaluate.py other.json totals for another file (.json list with a ddc field)
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from ddc_classifier import DDCClassifier

path = sys.argv[1] if len(sys.argv) > 1 else HERE / "test_books.json"
books = json.loads(Path(path).read_text(encoding="utf-8"))
engine, groups = DDCClassifier(), defaultdict(Counter)
for book in books:
    result = engine.classify({k: v for k, v in book.items() if k != "ddc"})
    got, true = result["ddc"] or "", book["ddc"]
    for g in ("ALL", result["confidence"]):
        groups[g]["books"] += 1
        groups[g]["number given"] += bool(got)
        groups[g]["exact"] += got == true
        groups[g]["3-digit"] += got[:3] == true[:3]
        groups[g]["1-digit"] += bool(got) and got[0] == true[0]
for g, c in groups.items():
    n = c.pop("books")
    print(f"{g:7} {n:5} books  " + "  ".join(f"{k} {100 * v / n:.0f}%" for k, v in c.items()))
