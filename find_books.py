#!/usr/bin/env python3
"""
find_books.py - fill your Candlelight Bookshelf.

Run it with no arguments and it asks you, one source at a time, where your
books are. Every source is optional:

    Goodreads export      no sign-in
    Audible               signs in on Amazon's page, in your browser (optional)
    Kindle                the Kindle app on this computer, or a list saved
                          from your browser with tools/kindle-export.html
    Amazon print books    your Amazon "Your Orders" data export
    Text list             one "Title | Author" per line

Or skip the questions and name things directly:

    python3 find_books.py goodreads_library_export.csv
    python3 find_books.py goodreads_library_export.csv --audible --kindle-app
    python3 find_books.py kindle_library.json "Your Orders.zip" --owner "Brian's"

It writes books.js, which index.html reads.
"""

import argparse
import glob
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from shelf.common import merge, sort_key, FORMAT_LABELS  # noqa: E402
from shelf import sources, covers, audible_import  # noqa: E402

CACHE_FILE = "covers_cache.json"
DESCRIPTION_LIMIT = 700


# ─────────────────────────────────────────────────────────────
#  Small helpers
# ─────────────────────────────────────────────────────────────

def ask(prompt, default=""):
    try:
        answer = input(prompt).strip()
    except EOFError:
        print()
        return default
    return answer or default


def yes(prompt, default=False):
    hint = "[Y/n]" if default else "[y/N]"
    a = ask(f"{prompt} {hint} ", "y" if default else "n").lower()
    return a.startswith("y")


def clean_path(p):
    # Dragging a file into a terminal often adds quotes or escaped spaces.
    p = p.strip().strip('"').strip("'").replace("\\ ", " ")
    return os.path.expanduser(p)


def downloads_dirs():
    home = os.path.expanduser("~")
    return [os.getcwd(), HERE, os.path.join(home, "Downloads")]


def find_first(patterns):
    for d in downloads_dirs():
        for pat in patterns:
            hits = sorted(glob.glob(os.path.join(d, pat)), key=os.path.getmtime, reverse=True)
            if hits:
                return hits[0]
    return None


def trim(text, limit=DESCRIPTION_LIMIT):
    if not text:
        return None
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return cut.rstrip(",;:.") + "…"


def rel(p):
    try:
        r = os.path.relpath(p)
        return r if not r.startswith("..") else p
    except ValueError:
        return p


def quoted(p):
    p = rel(p)
    return f'"{p}"' if " " in p else p


# ─────────────────────────────────────────────────────────────
#  The questions (run with no arguments)
# ─────────────────────────────────────────────────────────────

def setup_wizard():
    plan = {"inputs": [], "audible": False, "remember_audible": False, "market": "us", "owner": ""}
    print()
    print("Candlelight Bookshelf")
    print("Let's find your books. Every step is optional. Press Enter to skip one.")

    # Goodreads
    print("\n1. Goodreads")
    gr = find_first(["goodreads_library_export*.csv"])
    if gr and yes(f"   Found {rel(gr)}. Use it?", True):
        plan["inputs"].append(gr)
    else:
        print("   (Goodreads: My Books > Import and export > Export Library)")
        p = ask("   Path to your Goodreads export: ")
        if p:
            plan["inputs"].append(clean_path(p))

    # Audible
    print("\n2. Audible")
    if audible_import.has_saved_sign_in():
        plan["audible"] = yes("   You're still signed in to Audible from last time. Include Audible?", True)
        plan["remember_audible"] = True
    else:
        print("   This needs your Amazon sign-in. It opens Amazon's own sign-in page in")
        print("   your browser, so your password goes to Amazon and never to this script.")
        print("   While it reads your library, this computer appears as an Audible device")
        print("   on your account. Afterward it signs out and removes that device, unless")
        print("   you ask it to remember you.")
        if yes("   Connect Audible?", False):
            if not audible_import.package_available():
                print("   Audible needs one extra package (the 'audible' Python package).")
                if yes("   Install it now?", True):
                    r = subprocess.run([sys.executable, "-m", "pip", "install", "audible"])
                    if r.returncode != 0:
                        print("   Install failed. Try:  python3 -m pip install audible")
            if audible_import.package_available():
                plan["audible"] = True
                codes = ", ".join(audible_import.MARKETPLACES)
                m = ask(f"   Which Audible store? ({codes}) [us]: ", "us").lower()
                if m not in audible_import.MARKETPLACES:
                    print(f"   Don't know '{m}'. Using us.")
                    m = "us"
                plan["market"] = m
                plan["remember_audible"] = yes("   Stay signed in for next time?", False)
            else:
                print("   Skipping Audible for now.")

    # Kindle
    print("\n3. Kindle")
    kj = find_first(["kindle_library*.json"])
    app = sources.find_kindle_app_library()
    if kj and yes(f"   Found {rel(kj)} (saved from your browser). Use it?", True):
        plan["inputs"].append(kj)
    elif app and yes("   Found the Kindle app's library on this computer. Use it?", True):
        plan["inputs"].append(app)
    else:
        print("   " + ("Other ways" if (kj or app) else "No Kindle list found. Two ways") +
              " to get one, neither asks for your password:")
        print("   - Install the Kindle app on this computer, sign in, let it sync, and run this again.")
        print("   - Or open tools/kindle-export.html in your browser and follow the steps.")
        p = ask("   Path to a Kindle list, if you have one: ")
        if p:
            plan["inputs"].append(clean_path(p))

    # Amazon print
    print("\n4. Print books you bought on Amazon")
    oz = find_first(["Your Orders*.zip", "Your Orders", "Retail.OrderHistory*.csv", "Order History*.csv",
                     "Order_History*.csv"])
    if oz and yes(f"   Found {rel(oz)}. Use it?", True):
        plan["inputs"].append(oz)
    else:
        print("   Amazon doesn't let scripts sign in for this, so it uses your data export:")
        print("   amazon.com/hz/privacy-central/data-requests/preview.html > Your Orders.")
        print("   It usually arrives by email in a few days.")
        p = ask("   Path to the export (zip or folder): ")
        if p:
            plan["inputs"].append(clean_path(p))

    # Anything else
    print("\n5. Anything else")
    p = ask("   A text list (Title | Author per line): ")
    if p:
        plan["inputs"].append(clean_path(p))

    plan["owner"] = ask("\nName for the brass plaque, like Brian's (Enter for none): ")

    if not plan["inputs"] and not plan["audible"]:
        print("\nNothing to put on the shelf yet. Run this again when you have a list.")
        sys.exit(0)
    return plan


def command_line_for(plan):
    parts = ["python3 find_books.py"] + [quoted(p) for p in plan["inputs"]]
    if plan["audible"]:
        parts.append("--audible")
        if plan["market"] != "us":
            parts.append(f"--audible-market {plan['market']}")
        if plan["remember_audible"] and not audible_import.has_saved_sign_in():
            parts.append("--remember-audible")
    if plan["owner"]:
        parts.append(f'--owner "{plan["owner"]}"')
    return " ".join(parts)


# ─────────────────────────────────────────────────────────────
#  Gathering, looking up, writing
# ─────────────────────────────────────────────────────────────

def gather(plan, shelves):
    books = []
    for path in plan["inputs"]:
        try:
            kind, found = sources.read_any(path, shelves)
        except sources.SourceError as e:
            print(f"  Skipped {rel(path)}: {e}")
            continue
        print(f"  {kind}: {len(found)} books from {rel(path)}")
        books += found
    if plan["audible"]:
        print("  Audible: reading your library...")
        try:
            found = audible_import.import_library(plan["market"], plan["remember_audible"])
            print(f"  Audible: {len(found)} audiobooks")
            books += found
        except audible_import.AudibleError as e:
            print(f"  Skipped Audible: {e}")
    return books


def look_up(books, args, out_dir):
    cache_path = os.path.join(out_dir, CACHE_FILE)
    cache = {} if args.refresh else covers.load_cache(cache_path)
    # Books that already have an Amazon cover and an author don't need a lookup.
    need = [b for b in books if not b.get("cover") or not b.get("author")]
    todo = [b for b in need if covers.cache_key(b) not in cache]
    if not need:
        return
    print(f"Looking up covers: {len(todo)} to find" +
          (f", {len(need) - len(todo)} already saved" if len(need) > len(todo) else ""))

    fetcher = covers.Fetcher(args.delay, os.environ.get("GOOGLE_BOOKS_API_KEY"))
    failures = done = 0
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {pool.submit(covers.find_details, fetcher, b): b for b in todo}
        try:
            for fut in as_completed(futures):
                b = futures[fut]
                done += 1
                try:
                    cache[covers.cache_key(b)] = fut.result()
                    mark = "+" if cache[covers.cache_key(b)].get("cover") else "-"
                except Exception as e:
                    failures += 1
                    mark = "!"
                    if failures == 1:
                        print(f"  network trouble ({str(e)[:160]}); will retry those next run")
                    if failures >= 6 and failures == done:
                        for f in futures:
                            f.cancel()
                        covers.save_cache(cache_path, cache)
                        print("\nCan't reach Google Books or Open Library. Check your internet connection,")
                        print("or run with --no-covers and let the page look covers up when you tap a book.")
                        return
                print(f"  [{done:>4}/{len(todo)}] {mark} {b['title'][:60]}")
                if done % 20 == 0:
                    covers.save_cache(cache_path, cache)
        except KeyboardInterrupt:
            print("\nStopped. Progress is saved; run again to finish.")
            for f in futures:
                f.cancel()
            covers.save_cache(cache_path, cache)
            sys.exit(1)
    covers.save_cache(cache_path, cache)

    for b in need:
        hit = cache.get(covers.cache_key(b)) or {}
        if hit.get("cover") and not b.get("cover"):
            b["cover"] = hit["cover"]
        if not b.get("author") and hit.get("authors"):
            b["author"] = hit["authors"]
        if b.get("sources") == ["print"] and hit.get("isbn_title"):
            b["title"] = hit["isbn_title"]
        if not b.get("description") and hit.get("description"):
            b["description"] = hit["description"]
        if not b.get("year") and hit.get("year"):
            b["year"] = hit["year"]
        if not b.get("pages") and hit.get("pages"):
            b["pages"] = hit["pages"]
    if failures:
        print(f"{failures} lookups failed on network errors. Run again to retry just those.")


def load_skip_list(path):
    """One entry per line: part of a title (case doesn't matter) or an exact
    ISBN or ASIN. Lines starting with # are notes."""
    entries = []
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                entries.append(line.lower())
    return entries


def skip_books(books, entries):
    keep, dropped = [], []
    for b in books:
        codes = {(b.get("isbn") or "").lower(), (b.get("asin") or "").lower()} - {""}
        title = b["title"].lower()
        if any(e in codes or e in title for e in entries):
            dropped.append(b)
        else:
            keep.append(b)
    return keep, dropped


PUBLIC_FIELDS = ("title", "author", "year", "pages", "minutes", "rating", "shelf", "cover", "description", "formats")


def write_books_js(path, books, owner):
    out = []
    for b in books:
        b = dict(b, description=trim(b.get("description")))
        out.append({k: b[k] for k in PUBLIC_FIELDS if b.get(k) not in (None, "", [])})
    payload = {
        "owner": owner,
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "count": len(out),
        "books": out,
    }
    body = json.dumps(payload, ensure_ascii=False, indent=1).replace("</", "<\\/")
    with open(path, "w", encoding="utf-8") as f:
        f.write("// Generated by find_books.py. Re-run the script to rebuild.\n")
        f.write(f"window.BOOKSHELF = {body};\n")


def main():
    ap = argparse.ArgumentParser(
        description="Fill the Candlelight Bookshelf. Run with no arguments to be asked step by step.")
    ap.add_argument("inputs", nargs="*",
                    help="Goodreads .csv, Kindle list (.json from tools/kindle-export.html, or the Kindle app's "
                         ".xml/.sqlite), Amazon 'Your Orders' export (.zip or folder), or a .txt list")
    ap.add_argument("--audible", action="store_true",
                    help="include your Audible library (signs in on Amazon's page in your browser)")
    ap.add_argument("--audible-market", default="us", choices=sorted(audible_import.MARKETPLACES),
                    help="which Audible store your account uses (default: us)")
    ap.add_argument("--remember-audible", action="store_true",
                    help="stay signed in to Audible for next time instead of signing out afterward")
    ap.add_argument("--audible-forget", action="store_true",
                    help="remove a saved Audible sign-in, and its device on your account, then exit")
    ap.add_argument("--kindle-app", action="store_true",
                    help="read the library of the Kindle app installed on this computer")
    ap.add_argument("--skip", metavar="FILE",
                    help="titles to leave off the shelf, one per line (default: skip_books.txt here, if it exists)")
    ap.add_argument("--setup", action="store_true", help="ask step by step (the default with no arguments)")
    ap.add_argument("-o", "--output", default=os.path.join(HERE, "books.js"),
                    help="where to write the book list (default: books.js next to this script)")
    ap.add_argument("--shelf", action="append", metavar="NAME",
                    help="Goodreads shelf to include, e.g. read, currently-reading, to-read. "
                         "Repeat for more. Default: read and currently-reading")
    ap.add_argument("--all-shelves", action="store_true", help="include every Goodreads shelf, to-read too")
    ap.add_argument("--owner", default="", help="name on the brass plaque, e.g. \"Brian's\"")
    ap.add_argument("--no-covers", action="store_true",
                    help="skip cover lookups (fast; the page looks covers up when you tap a book)")
    ap.add_argument("--refresh", action="store_true", help="ignore saved lookups and look everything up again")
    ap.add_argument("--workers", type=int, default=3, help="parallel lookups (default: 3)")
    ap.add_argument("--delay", type=float, default=0.35, help="seconds between requests (default: 0.35)")
    args = ap.parse_args()

    try:
        sys.stdout.reconfigure(errors="replace")
    except AttributeError:
        pass

    if args.audible_forget:
        print(audible_import.forget())
        return

    if args.setup or (not args.inputs and not args.audible and not args.kindle_app):
        plan = setup_wizard()
        asked = True
    else:
        plan = {"inputs": [clean_path(p) for p in args.inputs], "audible": args.audible,
                "remember_audible": args.remember_audible, "market": args.audible_market,
                "owner": args.owner}
        asked = False
        if args.kindle_app:
            app = sources.find_kindle_app_library()
            if app:
                plan["inputs"].append(app)
            else:
                print("Couldn't find the Kindle app's library on this computer. "
                      "See tools/kindle-export.html for the browser way.")

    shelves = None if args.all_shelves else set(args.shelf or ["read", "currently-reading"])
    print("\nReading your books")
    books = gather(plan, shelves)
    if not books:
        sys.exit("No books found. If you used a Goodreads export, try --all-shelves.")

    books = merge(books)
    if not args.no_covers:
        look_up(books, args, os.path.dirname(os.path.abspath(args.output)))
        books = merge(books)  # print orders now have authors, so they can match
    skip_path = args.skip or os.path.join(HERE, "skip_books.txt")
    if os.path.exists(skip_path):
        books, dropped = skip_books(books, load_skip_list(skip_path))
        if dropped:
            print(f"Left off {len(dropped)} titles listed in {rel(skip_path)}")
    elif args.skip:
        print(f"Can't find {args.skip}; skipping nothing.")
    books.sort(key=sort_key)

    counts = {}
    for b in books:
        for f in b["formats"]:
            counts[f] = counts.get(f, 0) + 1
    with_cover = sum(1 for b in books if b.get("cover"))
    detail = ", ".join(f"{n} {FORMAT_LABELS[f]}" for f, n in counts.items())
    print(f"\n{len(books)} books on the shelf" + (f" ({detail})" if detail else "") +
          f", {with_cover} with covers.")

    write_books_js(args.output, books, plan["owner"])
    print(f"Wrote {rel(args.output)}. Open index.html in your browser.")
    if asked:
        print("\nNext time, the same thing without the questions:")
        print("  " + command_line_for(plan))


if __name__ == "__main__":
    main()
