"""Readers for every kind of book list we understand. None of these need a sign-in.

    Goodreads library export        .csv
    Plain text list                 .txt   (Title | Author, one per line)
    Kindle list from the browser    .json  (made by tools/kindle-export.html)
    Kindle desktop app library      KindleSyncMetadataCache.xml or BookData.sqlite
    Amazon "Your Orders" export     .zip, a folder, or the CSV inside it

Each reader returns a list of book dicts from shelf.common.new_book.
"""

import csv
import glob
import io
import json
import os
import plistlib
import re
import shutil
import sqlite3
import tempfile
import xml.etree.ElementTree as ET
import zipfile

from .common import new_book, tidy, flip_name, join_authors


class SourceError(Exception):
    pass


# ─────────────────────────────────────────────────────────────
#  Goodreads
# ─────────────────────────────────────────────────────────────

def _digits(raw, allow_x=False):
    return re.sub(r"[^0-9Xx]" if allow_x else r"[^0-9]", "", raw or "").upper()


def read_goodreads(rows, shelves=None):
    books = []
    for row in rows:
        shelf = tidy(row.get("Exclusive Shelf", ""))
        if shelves and shelf not in shelves:
            continue
        title = tidy(row.get("Title"))
        if not title:
            continue
        isbn13, isbn10 = _digits(row.get("ISBN13")), _digits(row.get("ISBN"), allow_x=True)
        isbn = isbn13 if len(isbn13) == 13 else (isbn10 if len(isbn10) == 10 else "")
        pages = _digits(row.get("Number of Pages"))
        year = _digits(row.get("Original Publication Year")) or _digits(row.get("Year Published"))
        rating = row.get("My Rating") or ""
        authors = [row.get("Author", "")]
        books.append(new_book(
            title, join_authors(authors),
            isbn=isbn,
            pages=int(pages) if pages else None,
            year=year or None,
            rating=int(rating) if rating.isdigit() and int(rating) > 0 else None,
            shelf=shelf or None,
            sources=["goodreads"],
        ))
    return books


# ─────────────────────────────────────────────────────────────
#  Plain text
# ─────────────────────────────────────────────────────────────

def read_text_list(path):
    books = []
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            title, _, author = line.partition("|")
            books.append(new_book(title, author, sources=["list"]))
    return books


# ─────────────────────────────────────────────────────────────
#  Kindle
# ─────────────────────────────────────────────────────────────

def read_kindle_json(path):
    """The file tools/kindle-export.html saves from read.amazon.com."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    items = data.get("items", data) if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise SourceError(f"{path} isn't a Kindle library export.")
    books = []
    for it in items:
        if not isinstance(it, dict) or not it.get("title"):
            continue
        origin = str(it.get("originType", "")).upper()
        if "SAMPLE" in origin:
            continue
        authors = it.get("authors") or []
        if isinstance(authors, str):
            authors = [authors]
        cover = it.get("productUrl") or it.get("imageUrl") or None
        if cover and not re.search(r"\.(jpe?g|png|gif)(\?|$)", cover, re.I):
            cover = None
        books.append(new_book(
            it["title"], join_authors(authors),
            asin=it.get("asin", ""), cover=cover,
            formats=["kindle"], sources=["kindle"],
        ))
    return books


def read_kindle_xml(path):
    """KindleSyncMetadataCache.xml from the Kindle desktop app (Windows, older Mac app)."""
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as e:
        raise SourceError(f"Couldn't read {path}: {e}")
    books = []
    for md in root.iter("meta_data"):
        kind = (md.findtext("cde_contenttype") or "EBOK").strip().upper()
        if kind != "EBOK":  # skips samples (EBSP) and personal documents (PDOC)
            continue
        title = md.findtext("title") or ""
        authors = [a.text or "" for a in md.iter("author")]
        year = (md.findtext("publication_date") or "")[:4]
        books.append(new_book(
            title, join_authors(authors),
            asin=(md.findtext("ASIN") or "").strip(),
            year=year if year.isdigit() else None,
            formats=["kindle"], sources=["kindle"],
        ))
    return books


def _blob_text(value):
    """The newer Mac Kindle app stores some names as binary plists."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bytes):
        if value.startswith(b"bplist"):
            try:
                obj = plistlib.loads(value)
            except Exception:
                return ""
            strings = []

            def walk(o):
                if isinstance(o, str):
                    if not o.startswith("$") and not o.startswith("NS"):
                        strings.append(o)
                elif isinstance(o, dict):
                    for v in o.values():
                        walk(v)
                elif isinstance(o, (list, tuple)):
                    for v in o:
                        walk(v)
            walk(obj.get("$objects", obj) if isinstance(obj, dict) else obj)
            return ", ".join(flip_name(s) for s in strings if s.strip())
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return ""
    return str(value)


def read_kindle_sqlite(path):
    """BookData.sqlite from the newer Kindle app for Mac. Best effort: Amazon
    doesn't document this file and changes it now and then."""
    # Copy first so we never touch the app's live database.
    tmp = tempfile.mkdtemp()
    copy = os.path.join(tmp, "BookData.sqlite")
    shutil.copy2(path, copy)
    for extra in ("-wal", "-shm"):
        if os.path.exists(path + extra):
            shutil.copy2(path + extra, copy + extra)
    try:
        con = sqlite3.connect(copy)
        cols = {r[1].upper() for r in con.execute("PRAGMA table_info(ZBOOK)")}
        if "ZDISPLAYTITLE" not in cols:
            raise SourceError("This Kindle database has a layout we don't recognize.")
        pick = ["ZDISPLAYTITLE"] + [c for c in ("ZDISPLAYAUTHOR", "ZBOOKID", "ZCONTENTTAGS", "ZRAWPUBLICATIONDATE")
                                    if c in cols]
        rows = con.execute(f"SELECT {', '.join(pick)} FROM ZBOOK").fetchall()
    except sqlite3.DatabaseError as e:
        raise SourceError(f"Couldn't read {path}: {e}")
    finally:
        try:
            con.close()
        except Exception:
            pass
        shutil.rmtree(tmp, ignore_errors=True)
    books = []
    for row in rows:
        r = dict(zip(pick, row))
        title = _blob_text(r.get("ZDISPLAYTITLE"))
        if not title:
            continue
        tags = _blob_text(r.get("ZCONTENTTAGS")).upper()
        if "SAMPLE" in tags or "PDOC" in tags:
            continue
        asin = re.sub(r"^A:|-.*$", "", _blob_text(r.get("ZBOOKID")))
        books.append(new_book(
            title, join_authors([_blob_text(r.get("ZDISPLAYAUTHOR"))]),
            asin=asin, formats=["kindle"], sources=["kindle"],
        ))
    return books


def kindle_app_locations():
    home = os.path.expanduser("~")
    local = os.environ.get("LOCALAPPDATA", os.path.join(home, "AppData", "Local"))
    return [
        # Windows, current Microsoft Store app
        os.path.join(local, "Packages", "AMZNKindle.AmazonKindleReadingApp_m1sc522ngdk36",
                     "LocalState", "Classic", "Data", "Cache", "KindleSyncMetadataCache.xml"),
        # Windows, classic Kindle for PC
        os.path.join(local, "Amazon", "Kindle", "Cache", "KindleSyncMetadataCache.xml"),
        # Mac, Kindle Classic
        os.path.join(home, "Library", "Containers", "com.amazon.Kindle", "Data", "Library",
                     "Application Support", "Kindle", "Cache", "KindleSyncMetadataCache.xml"),
        os.path.join(home, "Library", "Application Support", "Kindle", "Cache", "KindleSyncMetadataCache.xml"),
        # Mac, current Kindle app
        os.path.join(home, "Library", "Containers", "com.amazon.Lassen", "Data", "Library",
                     "Protected", "BookData.sqlite"),
    ]


def find_kindle_app_library():
    for p in kindle_app_locations():
        if os.path.exists(p):
            return p
    return None


# ─────────────────────────────────────────────────────────────
#  Amazon "Request your data" order export (print books)
# ─────────────────────────────────────────────────────────────

ISBN10 = re.compile(r"^\d{9}[\dX]$")

# Amazon's "Department" column holds the binding for books.
PRINT_BINDINGS = {
    "paperback", "hardcover", "mass market paperback", "spiral-bound", "plastic comb",
    "board book", "library binding", "school & library binding", "perfect paperback",
    "flexibound", "leather bound", "bonded leather", "imitation leather", "turtleback",
    "loose leaf", "ring-bound", "unknown binding", "textbook binding", "paperback bunko",
    "tankobon softcover", "tankobon hardcover", "comic", "staple bound", "rag book",
    "bath book", "card book", "pamphlet", "sheet music", "hardcover-spiral",
}
AUDIO_CD = {"audio cd", "mp3 cd", "audio cassette"}
DIGITAL_AUDIO = {"digital audiobook", "audible audiobook"}


def _first(row, *names):
    for n in names:
        if n in row and row[n]:
            return row[n]
    return ""


def clean_product_name(name):
    """Amazon product names carry edition and series clutter:
    'The Productive Programmer (Theory in Practice (O'Reilly))' -> 'The Productive Programmer'."""
    t = tidy(name)
    while True:
        # strip one trailing bracketed group, allowing one level of nesting
        new = re.sub(r"\s*[\(\[](?:[^()\[\]]|[\(\[][^()\[\]]*[\)\]])*[\)\]]\s*$", "", t)
        if new == t or not new:
            break
        t = new
    t = re.sub(r":\s*a novel\s*$", "", t, flags=re.I)
    return t.strip() or tidy(name)


def read_order_rows(rows):
    """Books in your Amazon order history. Newer exports name the binding in a
    'Department' column (Paperback, Hardcover...). Older ones don't, so there we
    fall back on the ISBN that Amazon uses as the product code for print books."""
    books = []
    for row in rows:
        status = _first(row, "Order Status", "OrderStatus").lower()
        if "cancel" in status or "return" in status:
            continue
        title = _first(row, "Product Name", "Title", "ProductName")
        if not title:
            continue
        asin = _first(row, "ASIN", "ASIN/ISBN", "Asin").strip().upper()
        isbn = asin if ISBN10.match(asin) else ""
        dept = _first(row, "Department", "Category").strip().lower()
        if dept and dept != "not available":
            if dept in PRINT_BINDINGS:
                fmt = "print"
            elif dept in AUDIO_CD and isbn:   # audiobooks on CD; music CDs have no ISBN
                fmt = "cd"
            elif dept in DIGITAL_AUDIO:
                fmt = "audible"
            else:
                continue
        elif isbn:
            fmt = "print"
        else:
            continue
        books.append(new_book(clean_product_name(title), "", isbn=isbn, asin=asin,
                              formats=[fmt], sources=["print"]))
    return books


def _is_order_csv(fieldnames):
    names = set(fieldnames or [])
    return ("ASIN" in names or "ASIN/ISBN" in names) and ("Product Name" in names or "Title" in names) \
        and "Exclusive Shelf" not in names


def _order_csvs_in(names):
    """Pick the order history CSVs out of an export, skipping the digital ones."""
    keep = []
    for n in names:
        base = os.path.basename(n).lower()
        if not base.endswith(".csv"):
            continue
        if "digital" in n.lower():
            continue
        if base.startswith("retail.orderhistory") or base in ("order history.csv", "orderhistory.csv"):
            keep.append(n)
    return keep


def read_amazon_export(path):
    """A zip from Amazon, the unzipped folder, or one of its CSVs."""
    books = []
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            names = _order_csvs_in(z.namelist())
            # Some exports nest zips inside the zip.
            inner = [n for n in z.namelist() if n.lower().endswith(".zip")]
            for n in names:
                with z.open(n) as f:
                    books += read_order_rows(csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")))
            for n in inner:
                with z.open(n) as f:
                    data = io.BytesIO(f.read())
                with zipfile.ZipFile(data) as z2:
                    for n2 in _order_csvs_in(z2.namelist()):
                        with z2.open(n2) as f2:
                            books += read_order_rows(csv.DictReader(io.TextIOWrapper(f2, encoding="utf-8-sig")))
            if not names and not inner:
                raise SourceError(f"No order history found in {path}.")
    elif os.path.isdir(path):
        files = _order_csvs_in(glob.glob(os.path.join(path, "**", "*.csv"), recursive=True))
        if not files:
            raise SourceError(f"No order history CSV found in {path}.")
        for fpath in files:
            with open(fpath, newline="", encoding="utf-8-sig") as f:
                books += read_order_rows(csv.DictReader(f))
    else:
        with open(path, newline="", encoding="utf-8-sig") as f:
            books = read_order_rows(csv.DictReader(f))
    return books


# ─────────────────────────────────────────────────────────────
#  Figure out what a file is
# ─────────────────────────────────────────────────────────────

def read_any(path, shelves=None):
    """Returns (description, books)."""
    if not os.path.exists(path):
        raise SourceError(f"Can't find {path}")
    low = path.lower()
    if os.path.isdir(path) or zipfile.is_zipfile(path):
        return "Amazon orders (print)", read_amazon_export(path)
    if low.endswith(".xml"):
        return "Kindle app", read_kindle_xml(path)
    if low.endswith(".sqlite"):
        return "Kindle app", read_kindle_sqlite(path)
    if low.endswith(".json"):
        return "Kindle", read_kindle_json(path)
    if low.endswith(".csv"):
        with open(path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            fields = reader.fieldnames or []
            if "Exclusive Shelf" in fields or ("Title" in fields and "Author" in fields):
                return "Goodreads", read_goodreads(reader, shelves)
            if _is_order_csv(fields):
                return "Amazon orders (print)", read_order_rows(reader)
        raise SourceError(f"{path} isn't a Goodreads export or an Amazon order history.")
    return "Book list", read_text_list(path)
