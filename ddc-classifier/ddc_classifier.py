"""
Rule-based Dewey Decimal number builder. No AI, no internet, standard library only.

  python ddc_classifier.py                                    ask for each field
  python ddc_classifier.py --title "..." --lcsh "A--B; C"     one book
  python ddc_classifier.py --file books.csv --out result.csv  many books (.csv or .json)

How a number is made
  1. Every LCSH heading is split into main heading + subdivisions.
  2. Literary works (…--Fiction, "English poetry") use language + form + period.
  3. Other headings are looked up in data/*.txt, and the number is extended with
     place (Table 2), period, and one standard subdivision (Table 1).
  4. The headings' numbers are compared. The first heading counts most; support from the
     title and from other headings adds weight.
  5. Title/summary words are used only when no heading gives a number.
To teach it a new subject, add a line to data/subjects.txt.
"""
import argparse
import csv
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
NOW = 2030                       # end year given to open ranges such as "1947-"


# ------------------------------------------------------------------ text helpers
def norm(text):
    """Lower-case, no accents, punctuation -> spaces (c++ and c# stay distinct)."""
    text = unicodedata.normalize("NFKD", str(text or "")).lower()
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"['’ʼ]", "", text).replace("&", " and ")
    return " ".join(re.sub(r"[^a-z0-9+#]+", " ", text).split())


def split_headings(value):
    items = value if isinstance(value, list) else re.split(r"[;|\n]+", str(value or ""))
    return [str(i).strip() for i in items if str(i).strip()]


def split_parts(heading):
    """'India -- History--20th century.' -> ['India', 'History', '20th century']"""
    parts = re.split(r"\s*(?:--|—|–(?!\d)| - )\s*", heading.strip())
    return [p.strip().rstrip(".") if not re.search(r"\b\w\.\w?\.?$", p) else p.strip()
            for p in parts if p.strip()]


def years(text):
    """Year range in a heading part, or None."""
    t = text.lower()
    m = re.search(r"to (\d{1,4})( b\.? ?c)?", t)
    if m:
        return (-3000, -int(m[1])) if m[2] else (0, int(m[1]))
    if re.search(r"b\.? ?c\b", t):
        return (-3000, -1)
    cents = [int(c) for c in re.findall(r"(\d{1,2})(?:st|nd|rd|th) century", t)]
    if cents:
        return ((cents[0] - 1) * 100, cents[-1] * 100 - 1)
    m = re.search(r"(\d{3,4})\s*[-–]\s*(\d{3,4})?", t)
    if m:
        return (int(m[1]), int(m[2]) if m[2] else NOW)
    m = re.search(r"\b(1\d{3}|20\d{2})\b", t)
    return (int(m[1]), int(m[1])) if m else None


def fmt(digits):
    """'3709' + ... -> DDC notation with the point after the third digit."""
    digits = digits.ljust(3, "0")
    tail = digits[3:].rstrip("0")
    return digits[:3] + ("." + tail if tail else "")


# ------------------------------------------------------------------ tables
def rows(name):
    for line in (DATA / name).read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            yield [c.strip() for c in line.split("|")]


@dataclass
class Subject:
    digits: str
    area_rule: str
    std: str          # digits that go before 0x, or "-" when none may be added

    def with_area(self, area):
        if self.area_rule == "-":
            return None
        if self.area_rule:
            return self.area_rule.replace(".", "").replace("+", area)
        return None if self.std == "-" else self.std + "09" + area


class Tables:
    def __init__(self, learned=True):
        self.learned = {"full": {}, "main": {}}       # counted from library records
        if learned and (DATA / "learned.txt").exists():
            for kind, key, digits, votes, total in rows("learned.txt"):
                self.learned[kind][key] = (digits, float(votes), float(total))
        self.subjects, self.areas, self.adjectives = {}, {}, {}
        for number, area_rule, std, names in rows("subjects.txt"):
            digits = number.replace(".", "")
            std = std.replace(".", "") or (digits.rstrip("0") if len(digits) == 3 else digits)
            subject = Subject(digits, area_rule, std)
            for name in names.split(";"):
                key = "--".join(norm(p) for p in name.split("--"))
                self.subjects.setdefault(key, subject)
        for code, names, adjs in rows("areas.txt"):
            for n in names.split(";"):
                self.areas.setdefault(norm(n), code)
            for a in filter(None, adjs.split(";")):
                self.adjectives.setdefault(norm(a), code)
        self.place_topics = {norm(t): rule for t, rule in rows("place_topics.txt")}
        self.std, self.std_order = {}, []
        for code, names in rows("subdivisions.txt"):
            self.std_order.append(code)
            for n in names.split(";"):
                self.std[norm(n)] = code
        self.occupations = {norm(n): code for code, names in rows("occupations.txt")
                            for n in names.split(";")}
        self.lang_adj, self.lang_code = {}, {}
        for base, language, adjs, codes in rows("languages.txt"):
            for a in [language] + adjs.split(";"):
                self.lang_adj.setdefault(norm(a), base)
            for c in [norm(language)] + [c for c in codes.split(";") if c]:
                self.lang_code.setdefault(c, base)
        self.periods = {}
        for kind, key, digits, start, end in rows("periods.txt"):
            self.periods.setdefault((kind, key), []).append((digits, int(start), int(end)))

    def period(self, kind, key, span):
        """Most suitable period digits for a year range ('' if nothing fits well)."""
        best, best_score = "", 0.5
        for digits, start, end in self.periods.get((kind, key), []):
            shared = min(end, span[1]) - max(start, span[0]) + 1
            if shared <= 0:
                continue
            if start <= span[0] and span[1] <= end:       # range fits inside the period
                score = 2 - (end - start) / 10000         # -> narrowest wins
                if span[1] - span[0] > 0:                 # and exact overlap beats it
                    score = 2 + shared / (end - start + 1)
            else:
                score = shared / (max(end, span[1]) - min(start, span[0]) + 1)
            if score >= best_score:
                best, best_score = digits, score
        return best

    def area(self, text):
        """Table 2 notation for a place name; 'Pune (India)' falls back to India."""
        key = norm(text)
        if key in self.areas:
            return self.areas[key]
        m = re.match(r"(.+?)\s*\((.+)\)$", text)
        if m:
            place, qualifier = norm(m[1]), norm(m[2].split(" : ")[0])   # (Conn. : Town)
            wider = self.areas.get(qualifier)
            exact = self.areas.get(place)
            if exact and (wider is None or exact.startswith(wider)):
                return exact
            return wider
        return None


# ------------------------------------------------------------------ results
@dataclass
class Candidate:
    digits: str
    quality: float
    heading: str
    steps: list = field(default_factory=list)
    score: float = 0.0

    @property
    def ddc(self):
        return fmt(self.digits)


FORMS = {"poetry": "1", "poems": "1", "drama": "2", "plays": "2", "fiction": "3",
         "stories": "3", "short stories": "3", "novels": "3", "essays": "4", "speeches": "5",
         "letters": "6", "wit and humor": "7", "literature": "", "prose literature": "8",
         "fictional works": "3", "juvenile fiction": "3", "juvenile poetry": "1", "juvenile drama": "2"}
FORM_NAMES = {"1": "poetry", "2": "drama", "3": "fiction", "4": "essays", "5": "speeches",
              "6": "letters", "7": "humour", "8": "miscellaneous writings", "": "literature"}
GENRES = {"detective and mystery stories": "0872", "science fiction": "08762",
          "fantasy fiction": "08766", "horror tales": "08738", "love stories": "085",
          "romance fiction": "085", "historical fiction": "081", "adventure stories": "087",
          "suspense fiction": "0872", "ghost stories": "08733", "spy stories": "0872",
          "thrillers fiction": "0872", "humorous stories": "", "bildungsromans": "",
          "domestic fiction": "", "short stories": "", "psychological fiction": "",
          "war stories": "", "western stories": "0874", "epistolary fiction": "",
          "political fiction": "", "autobiographical fiction": ""}
CRITICISM = {"history and criticism", "criticism and interpretation", "criticism textual",
             "themes motives", "theory etc", "characters", "technique"}
LANG_PARTS = {"grammar": "5", "syntax": "5", "morphology": "5", "verb": "5",
              "dictionaries": "3", "etymology": "2", "phonology": "15", "orthography and spelling": "1",
              "usage": "8", "textbooks for foreign speakers": "8", "conversation and phrase books": "8",
              "spoken": "8", "readers": "86", "vocabulary": "81", "dialects": "7", "slang": "7"}
TEAMS = {"baseball": "79635764", "football": "79633264", "basketball": "79632364",
         "soccer": "79633463", "hockey": "79696264"}
ANCIENT = {"495": "38", "62": "32", "54": "34", "51": "31", "55": "35", "567": "35",
           "45": "37", "5694": "33"}
STOP = set("the a an of and in on for to with from by its introduction guide new book".split())


class DDCClassifier:
    def __init__(self):
        self.t = Tables()

    # -------------------------------------------------------------- public
    def classify(self, book):
        book = clean_record(book)
        headings = split_headings(book["lcsh"])
        notes = []
        candidates = [c for c in [self.literary_work(book, headings, notes)] if c]
        if not candidates:
            for position, heading in enumerate(headings):
                c = self.from_heading(heading, book, headings)
                if c:
                    c.score = c.quality * (1.0, 0.75, 0.6)[position] if position < 3 else c.quality * 0.5
                    candidates.append(c)
                else:
                    notes.append(f"No rule for heading: {heading}")
            self.weigh(candidates, book)
        source = "LCSH"
        if not candidates:
            candidates, source = self.from_keywords(book), "title/summary words"
        candidates.sort(key=lambda c: (-c.score, c.digits))    # tie -> lower number (first-of-two)
        if not candidates:
            return {"title": book["title"], "ddc": None, "confidence": "none", "source": None,
                    "steps": [], "alternatives": [],
                    "notes": notes + ["No rule matched. Add the subject to data/subjects.txt."]}
        best = candidates[0]
        alternatives = []
        for c in candidates[1:]:
            if c.ddc != best.ddc and c.ddc not in alternatives:
                alternatives.append(c.ddc)
        if source != "LCSH" or best.quality < 0.6:
            confidence = "low"
        else:
            confidence = "medium"       # there is no "high": a cataloguer should still check
        return {"title": book["title"], "ddc": best.ddc, "confidence": confidence,
                "source": source, "steps": [f"Heading used: {best.heading}"] + best.steps,
                "alternatives": alternatives[:3], "notes": notes}

    # -------------------------------------------------------------- choosing
    def weigh(self, candidates, book):
        title = {self.stem(w) for w in norm(book["title"]).split()} - STOP
        for c in candidates:
            words = {self.stem(w) for w in norm(c.heading.split("--")[0]).split()} - STOP
            if words & title:
                c.score += 0.25
            if any(o is not c and o.digits[:3] == c.digits[:3] for o in candidates):
                c.score += 0.15

    @staticmethod
    def stem(word):
        for end, new in (("ies", "y"), ("ing", ""), ("s", "")):
            if word.endswith(end) and len(word) > len(end) + 3:
                return word[:-len(end)] + new
        return word

    # -------------------------------------------------------------- literature
    def lit_heading(self, main):
        """(base or None, form digit, genre digits) when the heading names a literature."""
        words = norm(main)
        for language, code in (("english", "82"),):
            m = re.match(rf"(.+) (?:{'|'.join(FORMS)}) {language}$", words)
            if m and "(" in main:                       # Indic fiction (English)
                form = words[len(m[1]) + 1:-len(language) - 1]
                return ("81" if m[1] == "canadian" else code), FORMS[form], ""
        for genre, digits in GENRES.items():
            if words == genre:
                return None, "3", digits
            if words.startswith(genre + " ") and words[len(genre) + 1:] in self.t.lang_adj:
                return self.t.lang_adj[words[len(genre) + 1:]], "3", digits
        for form in sorted(FORMS, key=len, reverse=True):
            if words.endswith(" " + form) and words[:-len(form) - 1] in self.t.lang_adj:
                return self.t.lang_adj[words[:-len(form) - 1]], FORMS[form], ""
            if words.startswith(form + " ") and words[len(form) + 1:] in self.t.lang_adj:
                return self.t.lang_adj[words[len(form) + 1:]], FORMS[form], ""
        return None

    def author_base(self, book, headings, steps):
        """Literature base numbers follow original language; English splits 81x / 82x by country."""
        for h in headings:
            lit = self.lit_heading(split_parts(h)[0])
            if lit and lit[0]:
                steps.append(f"Literature named in heading '{h}' -> {lit[0]}")
                return lit[0], 1.0
        nationality = norm(book["author_nationality"])
        language = norm(book["original_language"] or book["language"])
        base = self.t.lang_code.get(language)
        if base and base != "82":
            steps.append(f"Original language {language} -> {base}")
            return base, 1.0
        country = self.t.adjectives.get(nationality) or self.t.areas.get(nationality)
        if country:
            american = country[0] in "78"
            if not base and nationality in self.t.lang_adj and self.t.lang_adj[nationality] not in ("81", "82"):
                base = self.t.lang_adj[nationality]
                steps.append(f"Author nationality {nationality} -> {base} (assumed original language)")
                return base, 0.8
            steps.append(f"English-language author, {nationality} -> {'81' if american else '82'}")
            return ("81" if american else "82"), 1.0
        for piece in re.split(r"[:;,\[\]]", f"{book['place']}:{book['publisher']}"):
            area = self.t.area(piece.strip())
            if area:
                base = "81" if area[0] in "78" else "82"
                steps.append(f"Author's country not given; guessed from place of publication "
                             f"'{piece.strip()}' -> {base}")
                return base, 0.7
        steps.append("Author's country not given; assumed American (81). "
                     "Give author_nationality to settle 81x or 82x")
        return "81", 0.5

    def literary_work(self, book, headings, notes):
        """A novel, poem or play itself (not a book about literature)."""
        form = None
        for h in headings:
            parts = split_parts(h)
            subs = [norm(p) for p in parts[1:]]
            if "comic books strips etc" in subs or norm(parts[0]) == "graphic novels":
                return None                                      # 741.5, not literature
            if CRITICISM & set(subs) or "authorship" in subs or "biography" in subs:
                return None
            for s in subs:
                if s in ("fiction", "fictional works", "juvenile fiction", "poetry", "juvenile poetry",
                         "drama", "juvenile drama"):
                    form = form or (FORMS[s], h)
            lit = self.lit_heading(parts[0])
            if lit and lit[1]:
                form = form or (lit[1], h)
        if not form:
            genre = norm(book["genre"])
            word = next((w for w in ("fiction", "novel", "poetry", "drama") if
                         re.search(rf"\b{w}\b", genre)), None)
            if not word or "nonfiction" in genre or "non fiction" in genre:
                return None
            form = (FORMS.get(word, "3"), f"genre: {book['genre']}")
        digit, heading = form
        steps = [f"Literary work, form: {FORM_NAMES[digit]} (-{digit})"]
        base, quality = self.author_base(book, headings, steps)
        life = years(book["author"])
        if life:
            year = life[0] + 30
            if life[1] != NOW:
                year = min(year, life[1])
            why = f"author born {life[0]}"
        else:
            span = years(book["original_year"] or book["year"])
            year, why = (span[0], "publication year (author's dates not given)") if span else (None, "")
            if span and not book["original_year"]:
                quality = min(quality, 0.9)
        period = self.t.period("lit", base, (year, year)) if year else ""
        if period:
            steps.append(f"Period from {why} -> {period}")
        return Candidate(base + digit + period, quality, heading, steps, quality)

    def literature_topic(self, main, parts):
        """Books about a literature: 'English fiction--19th century--History and criticism'."""
        lit = self.lit_heading(main)
        if not lit:
            return None
        base, form, genre = lit
        if not base:
            return None
        steps = [f"{main} -> {base}{form}"]
        span = next((years(p) for p in parts if years(p)), None)
        period = self.t.period("lit", base, span) if span else ""
        if period:
            steps.append(f"Period -> {period}")
        if not form:
            digits = base + ("0900" + period if period else "09")
        elif period:
            digits = base + form + period + "09"
        else:
            digits = base + form + (genre + "09" if genre else "009")
        steps.append("History and criticism -> 09")
        return Candidate(digits, 1.0, "--".join([main] + parts), steps)

    # -------------------------------------------------------------- one heading
    # smallest number of votes needed before library records are believed
    FULL_VOTES, MAIN_VOTES = 3, 0.25

    def from_heading(self, heading, book, headings):
        """Rules first; library records (data/learned.txt) decide where they are stronger."""
        parts = split_parts(heading)
        if not parts:
            return None
        keys = [norm(p) for p in parts]
        whole = self.t.learned["full"].get("--".join(keys))
        found = self.from_rules(heading, book, headings)
        no_rule = found is None or found.quality < 0.6
        # one book must not overrule a DDC rule, but it helps where there is no rule
        # records that only agree on a shorter form of the rule's number add nothing to it
        coarser = whole and not no_rule and found.digits.startswith(whole[0])
        if whole and not coarser and whole[1] >= (1 if no_rule else self.FULL_VOTES):
            return self.from_records(whole, "--".join(parts), [], heading, 1.0)
        record = self.t.learned["main"].get(keys[0])
        if record and not self.t.area(parts[0]):
            if no_rule and record[1] >= self.MAIN_VOTES:
                return self.from_records(record, parts[0], parts[1:], heading,
                                         0.95 if record[1] >= 1 else 0.7)
        if not found and whole:
            return self.from_records(whole, "--".join(parts), [], heading, 0.7)
        return found

    def from_records(self, record, name, rest, heading, quality):
        digits, votes, total = record
        std = digits.rstrip("0") if len(digits) == 3 else digits
        c = self.build(Subject(digits, "", std), name, rest, heading, quality)
        c.steps.insert(0, f"Library records: {votes / total:.0%} of the votes for this heading agree")
        return c

    def from_rules(self, heading, book, headings):
        parts = split_parts(heading)
        if not parts:
            return None
        main, rest = parts[0], parts[1:]
        keys = [norm(p) for p in parts]
        for n in range(len(parts), 1, -1):                       # heading with subdivisions listed
            subject = self.t.subjects.get("--".join(keys[:n]))
            if subject:
                return self.build(subject, "--".join(parts[:n]), parts[n:], heading, 1.0)
        if "comic books strips etc" in keys[1:]:
            area = self.t.area(book["place"]) or self.t.adjectives.get(norm(book["author_nationality"]))
            return self.build(self.t.subjects["graphic novels"], "Comic books, strips, etc.", [],
                              heading, 0.9, area)
        for sport, digits in TEAMS.items():
            if keys[0].endswith(f"{sport} team"):
                return Candidate(digits, 0.9, heading, [f"{sport.title()} team -> {fmt(digits)}"])
        if keys[0].endswith("fictitious character"):
            return None
        for finder in (self.place, self.occupation):
            found = finder(main, rest, heading, book, headings)
            if found:
                return found
        if keys[0] in self.t.subjects:
            return self.build(self.t.subjects[keys[0]], main, rest, heading, 1.0)
        found = self.literature_topic(main, rest) or self.language(main, rest, heading)
        if found:
            return found
        if keys[0].endswith(" in literature"):
            return Candidate("809933", 0.9, heading, ["Theme in literature -> 809.933"])
        if keys[0].endswith(" in motion pictures"):
            return Candidate("79143652", 0.9, heading, ["Theme in films -> 791.43652"])
        if re.match(r"[^,]+, .*\b\d{4}\b", main):                # a person: other headings decide
            return None
        # "Art, Indic" -> Art + India
        if "," in main:
            stem, adj = main.rsplit(",", 1)
            area, subject = self.t.adjectives.get(norm(adj)), self.t.subjects.get(norm(stem))
            if subject and area:
                return self.build(subject, stem, rest, heading, 1.0, area)
        bare = norm(re.sub(r"\(.*?\)", "", main))
        for key, quality in ((bare, 0.95), (bare + "s", 0.9), (bare.rstrip("s"), 0.9)):
            if key in self.t.subjects:
                return self.build(self.t.subjects[key], key, rest, heading, quality)
        # longest known subject inside the heading: "Mathematics teachers"
        words = bare.split()
        for size in range(len(words) - 1, 0, -1):
            for start in range(len(words) - size, -1, -1):
                key = " ".join(words[start:start + size])
                if len(key) > 3 and key in self.t.subjects:
                    c = self.build(self.t.subjects[key], key, rest, heading, 0.45)
                    c.steps.insert(0, f"No exact rule for '{main}'; used the part '{key}'")
                    return c
        return None

    def read_subdivisions(self, rest):
        area, span, stds, ignored = None, None, [], []
        for p in rest:
            key = norm(p)
            if key in self.t.std:
                stds.append(self.t.std[key])
            elif self.t.area(p):
                area = self.t.area(p)                            # most specific place comes last
            elif years(p):
                span = span or years(p)
            else:
                ignored.append(p)
        return area, span, stds, ignored

    def build(self, subject, name, rest, heading, quality, area=None):
        """Base number + place / period / one standard subdivision."""
        digits, steps = subject.digits, [f"{name} -> {fmt(subject.digits)}"]
        found_area, span, stds, ignored = self.read_subdivisions(rest)
        area = found_area or area
        if any(norm(p) == "bibliography" for p in rest):
            return Candidate("016" + digits.rstrip("0"), quality, heading,
                             steps + [f"Bibliography of a subject -> 016 + {fmt(digits)}"])
        std = min((s for s in stds if s != "09"), key=self.t.std_order.index, default=None)
        built_in = bool(subject.area_rule) and subject.area_rule != "-"
        if built_in and area:
            digits = subject.with_area(area)
            steps.append(f"Place, added directly -> {fmt(digits)}")
        elif subject.std == "-" and (std or area or span):
            steps.append("Topic is only part of this number, so no subdivision is added")
        elif std:
            digits = subject.std + std
            if std in ("071", "072") and area:
                digits += "0" + area
            steps.append(f"Standard subdivision -{std} (Table 1) -> {fmt(digits)}")
        elif area and subject.with_area(area):
            digits = subject.with_area(area)
            steps.append(f"Place -09 + {area} (Tables 1 and 2) -> {fmt(digits)}")
        elif (span or "09" in stds) and subject.std != "-":
            century = {15: "031", 16: "032", 17: "033", 18: "034", 19: "04", 20: "05"}
            one_century = span and span[0] // 100 == min(span[1], 2099) // 100
            extra = century.get(span[0] // 100, "") if one_century else ""
            digits = subject.std + "09" + extra
            steps.append(f"History/period (Table 1) -> {fmt(digits)}")
        if ignored:
            steps.append("Not used in the number: " + ", ".join(ignored))
        return Candidate(digits, quality, heading, steps)

    # -------------------------------------------------------------- places
    def history(self, area, span, steps):
        """9 + Table 2 + period. Returns (digits, digits to put before 0x)."""
        if span and span[1] < 500 and area in ANCIENT:
            area, span = ANCIENT[area], None
        if area[0] == "1":                                       # regions: 909.09 + rest of -1
            digits = "90909" + area[1:]
            steps.append(f"History of region: 909.09 -> {fmt(digits)}")
            return digits, digits
        digits = ("9" + area).ljust(3, "0")
        steps.append(f"History of place: 9 + {area} -> {fmt(digits)}")
        table = "41" if area == "42" else area
        period = self.t.period("hist", table, span) if span else ""
        if period:
            digits += period
            steps.append(f"Period {span[0]}-{'' if span[1] == NOW else span[1]} -> {fmt(digits)}")
            return digits, digits
        return digits, digits if table in ("73", "4") else digits + "0"

    def place(self, main, rest, heading, book, headings):
        area = self.t.area(main)
        if not area:
            return None
        span = next((years(p) for p in rest if years(p)), None)
        # "India--Politics and government" / "United States--Foreign relations--India"
        rule = topic = None
        for p in rest:
            if norm(p) in self.t.place_topics:
                rule, topic = self.t.place_topics[norm(p)], p
                break
        steps, quality = [], 1.0
        if rule is None:
            subject = next((self.t.subjects[norm(p)] for p in rest
                            if norm(p) in self.t.subjects), None)
            if subject:
                return self.build(subject, rest[0], rest[1:], heading, 0.9, area)
            rule, quality = "HISTORY", 0.6 if rest else 0.8
        if rule == "HISTORY":
            digits, prefix = self.history(area, span, steps)
            if topic == "Biography" or norm(rest[-1] if rest else "") == "biography":
                digits = prefix + "092"
                steps.append(f"Biography -092 -> {fmt(digits)}")
        else:
            digits = rule.replace("+", area)
            steps.append(f"{topic} + place {area} -> {fmt(digits)}")
            second = next((self.t.area(p) for p in rest if self.t.area(p)), None)
            if second and topic in ("Foreign relations", "Relations"):
                digits += "0" + second
                steps.append(f"Relations with second place: 0 + {second} -> {fmt(digits)}")
        if any(norm(p) == "bibliography" for p in rest):
            digits = "016" + digits.rstrip("0")
            steps.append(f"Bibliography -> {fmt(digits)}")
        return Candidate(digits, quality, heading, steps)

    # -------------------------------------------------------------- people
    def occupation(self, main, rest, heading, book, headings):
        key, area = norm(main), None
        code = self.t.occupations.get(key)
        adj = None
        if not code and "," in main:
            stem, adj = (norm(x) for x in main.rsplit(",", 1))
            code, area = self.t.occupations.get(stem), self.t.adjectives.get(adj)
        if not code or not (rest or adj):
            return None
        found, span, _, _ = self.read_subdivisions(rest)
        area = found or area
        # active years of the person named in the author/subject headings
        for h in headings:
            person = split_parts(h)[0]
            if not span and re.match(r"[^,]+, .*\d{4}\s*-", person) and norm(person) not in self.t.subjects:
                born, died = years(person)
                active = min(born + 55, died)
                span = (active, active)
        steps = [f"Biography of {main}"]
        if code == "HISTORY":
            if not area:
                return None
            digits, prefix = self.history(area, span, steps)
            digits = prefix + "092"
        elif code.startswith("LIT"):
            form = code[3:]
            base = self.t.lang_adj.get(adj or "")
            if not base:
                base = "81" if area and area[0] in "78" else "82"
                quality = 0.7
            else:
                quality = 1.0
            period = self.t.period("lit", base, span) if span else ""
            digits = base + form + period if form else base + "09"
            steps.append(f"Authors are classed with their literature -> {fmt(digits)}")
            return Candidate(digits, quality, heading, steps)
        else:
            digits = code + "092"
        steps.append(f"Classed with field of work + -092 -> {fmt(digits)}")
        return Candidate(digits, 1.0, heading, steps)

    # -------------------------------------------------------------- languages
    def language(self, main, rest, heading):
        m = re.match(r"(.+) languages?$", norm(main))
        base = self.t.lang_adj.get(m[1]) if m else None
        if not base:
            return None
        base = "4" + ("2" if base == "81" else base[1:])
        steps = [f"{main} -> {fmt(base)}"]
        for p in rest:
            if norm(p) in LANG_PARTS:
                digits = base + LANG_PARTS[norm(p)]
                steps.append(f"{p} (Table 4) -> {fmt(digits)}")
                return Candidate(digits, 1.0, heading, steps)
        area, _, stds, _ = self.read_subdivisions(rest)
        std = min(stds, key=self.t.std_order.index, default=None)
        if std:
            base += std
            steps.append(f"Standard subdivision -{std} -> {fmt(base)}")
        elif area:
            base += "09" + area
            steps.append(f"Place -> {fmt(base)}")
        return Candidate(base, 1.0, heading, steps)

    # -------------------------------------------------------------- fallback
    def from_keywords(self, book):
        found = {}
        for text, weight in ((book["title"], 3), (book["summary"], 1)):
            words = norm(text).split()
            stems = [self.stem(w) for w in words]
            for size in range(4, 0, -1):
                for i in range(len(words) - size + 1):
                    # a list, not a set: set order changes between runs; exact words go first
                    for key in (" ".join(words[i:i + size]), " ".join(stems[i:i + size])):
                        subject = self.t.subjects.get(key) or self.t.subjects.get(key + "s")
                        if subject and len(key) > 3:
                            c = found.setdefault(subject.digits, Candidate(
                                subject.digits, 0.4, f"word in title/summary: {key}",
                                [f"'{key}' -> {fmt(subject.digits)}"]))
                            c.score += weight * size
                            break
        return list(found.values())


# ------------------------------------------------------------------ input / output
ALIASES = {
    "title": ("title", "book title", "name"),
    "summary": ("summary", "description", "abstract"),
    "lcsh": ("lcsh", "subjects", "subject", "subject headings"),
    "author": ("author", "authors", "creator"),
    "publisher": ("publisher",),
    "place": ("place", "publication place", "place of publication"),
    "year": ("year", "date", "publication year", "published"),
    "original_year": ("original year", "first published"),
    "language": ("language", "lang"),
    "original_language": ("original language",),
    "author_nationality": ("author nationality", "nationality", "author country"),
    "genre": ("genre", "form"),
}


def clean_record(record):
    given = {norm(k): v for k, v in record.items() if v not in (None, "")}
    out = {}
    for name, keys in ALIASES.items():
        value = next((given[k] for k in keys if k in given), "")
        if isinstance(value, list) and name != "lcsh":
            value = "; ".join(map(str, value))
        out[name] = value if isinstance(value, list) else str(value)
    return out


def show(result):
    print(f"\n{result['title'] or '(no title)'}")
    print(f"  DDC:        {result['ddc'] or 'not found'}")
    print(f"  Confidence: {result['confidence']}" +
          (f" (from {result['source']})" if result["source"] else ""))
    for s in result["steps"]:
        print(f"    - {s}")
    if result["alternatives"]:
        print(f"  Other options: {', '.join(result['alternatives'])}")
    for n in result["notes"]:
        print(f"  Note: {n}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Rule-based DDC number builder")
    for name in ALIASES:
        p.add_argument("--" + name.replace("_", "-"), default="")
    p.add_argument("--file", help="CSV or JSON file of books")
    p.add_argument("--out", help="write results to this CSV file")
    args = vars(p.parse_args())
    path, out = args.pop("file"), args.pop("out")
    if path:
        with open(path, encoding="utf-8-sig", newline="") as f:
            books = json.load(f) if path.lower().endswith(".json") else list(csv.DictReader(f))
        books = books if isinstance(books, list) else [books]
    elif any(args.values()):
        books = [args]
    else:
        print("Enter book details (press Enter to skip). Separate LCSH headings with ;")
        books = [{name: input(f"  {name.replace('_', ' ')}: ") for name in ALIASES}]
    engine = DDCClassifier()
    results = [engine.classify(b) for b in books]
    if out:
        with open(out, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["title", "ddc", "confidence", "source", "alternatives", "steps", "notes"])
            for r in results:
                w.writerow([r["title"], r["ddc"] or "", r["confidence"], r["source"] or "",
                            "; ".join(r["alternatives"]), " | ".join(r["steps"]), " | ".join(r["notes"])])
        print(f"{len(results)} books -> {out}")
    else:
        for r in results:
            show(r)


if __name__ == "__main__":
    main()
