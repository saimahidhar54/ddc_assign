"""Run: python -m unittest"""
import io
import unittest

from marc_to_jsonl import parse, records


def marc(kind, fields):
    """Build one MARC record from (tag, text) pairs; '$' marks a subfield."""
    directory, body = "", b""
    for tag, text in fields:
        data = text.replace("$", "\x1f").encode("utf-8") + b"\x1e"
        directory += f"{tag}{len(data):04}{len(body):05}"
        body += data
    base = 24 + len(directory) + 1
    length = base + len(body) + 1
    leader = f"{length:05}n{kind}m a22{base:05} a 4500"
    return (leader + directory).encode("ascii") + b"\x1e" + body + b"\x1d"


FIELDS = [("082", "00$a954.03/5$222"), ("100", "1 $aRāo, Anil,$d1950-"),
          ("245", "14$aThe freedom movement :$ba study /"), ("264", " 1$aDelhi :$bSample Press,"),
          ("650", " 0$aNationalism$zIndia$xHistory."), ("650", " 7$aIgnored$2fast"),
          ("600", "10$aGandhi,$cMahatma,$d1869-1948.")]


class MarcTests(unittest.TestCase):
    def test_book(self):
        raw = marc("a", FIELDS)
        book = parse(next(records(io.BytesIO(raw))))
        self.assertEqual(book["ddc"], "954.035")
        self.assertEqual(book["edition"], "22")
        self.assertEqual(book["title"], "freedom movement")
        self.assertEqual(book["author"], "Rāo, Anil, 1950-")
        self.assertEqual(book["publisher"], "Sample Press")
        self.assertEqual(book["lcsh"], ["Nationalism--India--History", "Gandhi, Mahatma, 1869-1948."])

    def test_skipped(self):
        self.assertIsNone(parse(marc("g", FIELDS)))              # not a book
        self.assertIsNone(parse(marc("a", FIELDS[1:])))          # no DDC number

    def test_truncated_file(self):
        with self.assertRaises(ValueError):
            list(records(io.BytesIO(marc("a", FIELDS)[:-10])))


if __name__ == "__main__":
    unittest.main()
