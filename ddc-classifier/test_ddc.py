"""Run: python -m unittest"""
import unittest
from ddc_classifier import DDCClassifier

E = DDCClassifier()

HEADINGS = {
    "India--History": "954",
    "India--History--British occupation, 1765-1947": "954.03",
    "India--History--1947-": "954.04",
    "United States--History--Civil War, 1861-1865": "973.7",
    "France--History--Revolution, 1789-1799": "944.04",
    "Greece--History--To 146 B.C.": "938",
    "Europe--History": "940",
    "World War, 1939-1945--Campaigns": "940.54",
    "India--Economic conditions": "330.954",
    "India--Politics and government": "320.954",
    "India--Description and travel": "915.404",
    "United States--Foreign relations--India": "327.73054",
    "Education--India": "370.954",
    "Education, Higher--United States": "378.73",
    "Constitutional law--India": "342.54",
    "Labor laws and legislation--India": "344.5401",
    "Art, Indic": "709.54",
    "Cooking, Italian": "641.5945",
    "Economics": "330",
    "Economics--Study and teaching": "330.071",
    "Mathematics--Study and teaching--United States": "510.71073",
    "Physics--Dictionaries": "530.03",
    "Science--Dictionaries": "503",
    "Science--Philosophy": "501",
    "Engineering--Periodicals": "620.005",
    "Philosophy--History": "109",
    "Python (Computer program language)--Dictionaries": "005.133",
    "Economics--Bibliography": "016.33",
    "English language--Grammar": "428.2",          # library practice; DDC rule: 425
    "Hindi language--Grammar": "491.435",
    "English fiction--19th century--History and criticism": "823.8093",   # library practice
    "American poetry--20th century--History and criticism": "811.509",
    "Tamil literature--History and criticism": "894.81109",
    "Science fiction, American--History and criticism": "813.0876209",
    "Shakespeare, William, 1564-1616--Criticism and interpretation": "822.33",
    "Physicists--Germany--Biography": "530.092",
}


class Tests(unittest.TestCase):
    def test_headings(self):
        for heading, expected in HEADINGS.items():
            with self.subTest(heading):
                self.assertEqual(E.classify({"lcsh": heading})["ddc"], expected)

    def test_literary_works(self):
        cases = [("Rowling, J. K., 1965-", "British", "823.914"),
                 ("Dickens, Charles, 1812-1870", "English", "823.8"),
                 ("Austen, Jane, 1775-1817", "English", "823.7"),
                 ("Morrison, Toni, 1931-2019", "American", "813.54"),
                 ("Roy, Arundhati, 1961-", "Indian", "823.914")]
        for author, nationality, expected in cases:
            with self.subTest(author):
                r = E.classify({"author": author, "author_nationality": nationality,
                                "lcsh": "Families--Fiction"})
                self.assertEqual(r["ddc"], expected)

    def test_person_classed_with_field(self):
        r = E.classify({"lcsh": "Gandhi, Mahatma, 1869-1948; Statesmen--India--Biography"})
        self.assertEqual(r["ddc"], "954.035")          # library practice; with -092: 954.035092

    def test_no_evidence_gives_no_number(self):
        self.assertIsNone(E.classify({"title": "Zzyzx"})["ddc"])

    def test_words_only_is_low_confidence(self):
        r = E.classify({"title": "Physics for beginners"})
        self.assertEqual((r["ddc"], r["confidence"]), ("530", "low"))


if __name__ == "__main__":
    unittest.main()
