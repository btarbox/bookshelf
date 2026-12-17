"""The book record, name tidying, and merging books that came from different places."""

import re
import unicodedata

# Where a copy of the book lives. Shown on the page as "Audible · Kindle · Print".
FORMAT_LABELS = {
    "audible": "Audible",
    "kindle": "Kindle",
    "print": "Print",
}

def new_book(title, author="", **extra):
    book = {
        "title": tidy(title),
        "author": tidy(author),
        "isbn": "",
        "asin": "",
        "pages": None,
        "minutes": None,
        "year": None,
        "rating": None,
        "shelf": None,
        "cover": None,
        "description": None,
        "formats": [],
        "sources": [],
    }
    book.update({k: v for k, v in extra.items() if v not in (None, "")})
    return book


def tidy(text):
    return re.sub(r"\s+", " ", (text or "").strip())


def flip_name(name):
    """'Weir, Andy' -> 'Andy Weir'. Kindle sometimes adds a trailing colon."""
    name = tidy(name).rstrip(":").strip()
    if name.count(",") == 1:
        last, first = [p.strip() for p in name.split(",")]
        if first and last and first.lower().rstrip(".") not in ("jr", "sr", "ii", "iii", "iv", "md", "phd"):
            return f"{first} {last}"
    return name


def join_authors(names):
    names = [flip_name(n) for n in names if n and tidy(n)]
    return ", ".join(dict.fromkeys(names))


def first_author(author):
    """Authors are stored 'First Last, First Last'. Return the first one."""
    return (author or "").split(",")[0].strip()


def search_title(title):
    """Strip series info and subtitles that confuse searches:
    'Skin Game (The Dresden Files, #15)' -> 'Skin Game'."""
    t = re.sub(r"\s*\([^)]*#\s*[\d.]+[^)]*\)\s*$", "", title)
    t = re.sub(r"\s*[\(\[][^)\]]*[\)\]]\s*$", "", t)
    t = t.split(":")[0]
    return t.strip() or title


def _fold(text):
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.lower()


def norm_title(title):
    t = _fold(search_title(title))
    t = re.sub(r"\b(a novel|unabridged|abridged)\b", "", t)
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    t = re.sub(r"^(the|a|an) ", "", t.strip())
    return re.sub(r"\s+", " ", t).strip()


def author_last(author):
    a = _fold(first_author(author))
    a = re.sub(r"[^a-z ]+", " ", a)
    parts = [p for p in a.split() if p not in ("jr", "sr", "ii", "iii", "iv", "phd", "md")]
    return parts[-1] if parts else ""


def match_key(book):
    return f"{norm_title(book['title'])}|{author_last(book['author'])}"


def sort_key(book):
    """Alphabetical by author's last name, then title."""
    last = author_last(book["author"]) or "~"
    title = re.sub(r"^(the|a|an)\s+", "", book["title"].lower())
    return (last, _fold(book["author"]), title)


# Which source wins when two disagree. Goodreads knows your rating and the
# edition you read; Amazon knows the exact cover.
_FIELD_PREFERENCE = {
    "rating": ["goodreads"],
    "shelf": ["goodreads"],
    "pages": ["goodreads", "print", "kindle", "audible"],
    "isbn": ["goodreads", "print"],
    "cover": ["audible", "kindle", "print", "goodreads", "list"],
    "description": ["audible", "goodreads", "kindle", "print", "list"],
}


def _rank(field, book):
    """Lower is better. Based on the source this record came from."""
    order = _FIELD_PREFERENCE.get(field, [])
    best = len(order)
    for s in book["sources"]:
        if s in order:
            best = min(best, order.index(s))
    return best


_FIELDS = ("isbn", "asin", "pages", "minutes", "year", "rating", "shelf", "cover", "description")


def merge(books):
    """Fold together books that are the same title by the same author,
    keeping every format they exist in."""
    merged = {}
    order = []
    for b in books:
        key = match_key(b)
        # Books with no author yet (print orders before lookup) only match on title
        # if exactly one existing book has that title.
        if not author_last(b["author"]):
            candidates = [k for k in merged if k.split("|")[0] == key.split("|")[0]]
            if len(candidates) == 1:
                key = candidates[0]
        if key not in merged:
            m = dict(b, formats=list(b["formats"]), sources=list(b["sources"]))
            # Remember which source supplied each field, so later sources
            # only replace it when they rank higher.
            m["_from"] = {f: _rank(f, b) for f in _FIELDS if b.get(f) not in (None, "")}
            merged[key] = m
            order.append(key)
            continue
        m = merged[key]
        for field in _FIELDS:
            theirs = b.get(field)
            if theirs in (None, ""):
                continue
            r = _rank(field, b)
            if m.get(field) in (None, "") or r < m["_from"].get(field, 99):
                m[field] = theirs
                m["_from"][field] = r
        if not m["author"] and b["author"]:
            m["author"] = b["author"]
        # Prefer the shorter, cleaner title (Goodreads-style beats "A Novel (Unabridged)").
        if b["sources"] and b["sources"][0] == "goodreads":
            m["title"] = b["title"]
        for f in b["formats"]:
            if f not in m["formats"]:
                m["formats"].append(f)
        for s in b["sources"]:
            if s not in m["sources"]:
                m["sources"].append(s)
    out = []
    for k in order:
        m = merged[k]
        m.pop("_from", None)
        out.append(m)
    return out
