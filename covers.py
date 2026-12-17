"""Cover art, descriptions and missing authors from Google Books and Open Library.
No sign-in needed."""

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .common import search_title, first_author, join_authors

USER_AGENT = "CandlelightBookshelf/2.0 (personal bookshelf generator)"


class Fetcher:
    def __init__(self, delay, api_key=None):
        self.delay = delay
        self.api_key = api_key
        self._lock = threading.Lock()
        self._last = 0.0

    def _pace(self):
        with self._lock:
            wait = self._last + self.delay - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()

    def get(self, url, as_json=True, tries=3):
        for attempt in range(tries):
            self._pace()
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    body = resp.read()
                    return json.loads(body) if as_json else resp.status
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503) and attempt < tries - 1:
                    time.sleep(2 ** (attempt + 1))
                    continue
                if e.code == 404:
                    return None
                raise
            except (urllib.error.URLError, TimeoutError):
                if attempt < tries - 1:
                    time.sleep(2 ** attempt)
                    continue
                raise
        return None

    def google(self, query):
        params = {"q": query, "maxResults": "3", "printType": "books"}
        if self.api_key:
            params["key"] = self.api_key
        url = "https://www.googleapis.com/books/v1/volumes?" + urllib.parse.urlencode(params)
        data = self.get(url)
        items = (data or {}).get("items", [])
        for item in items:
            info = item.get("volumeInfo", {})
            links = info.get("imageLinks", {})
            thumb = links.get("thumbnail") or links.get("smallThumbnail")
            if thumb:
                thumb = thumb.replace("http://", "https://").replace("&edge=curl", "")
            if thumb or info.get("authors"):
                return {
                    "cover": thumb,
                    "description": info.get("description"),
                    "year": (info.get("publishedDate") or "")[:4] or None,
                    "authors": join_authors(info.get("authors") or []),
                    "title": info.get("title"),
                    "pages": info.get("pageCount"),
                }
        return None

    def openlibrary_isbn(self, isbn):
        url = f"https://covers.openlibrary.org/b/isbn/{isbn}-L.jpg?default=false"
        if self.get(url, as_json=False) == 200:
            return {"cover": url.replace("?default=false", "")}
        return None

    def openlibrary_search(self, title, author):
        params = {"title": title, "limit": "1", "fields": "cover_i,first_publish_year,author_name"}
        if author:
            params["author"] = author
        url = "https://openlibrary.org/search.json?" + urllib.parse.urlencode(params)
        data = self.get(url)
        docs = (data or {}).get("docs", [])
        if docs:
            d = docs[0]
            return {
                "cover": f"https://covers.openlibrary.org/b/id/{d['cover_i']}-L.jpg" if d.get("cover_i") else None,
                "year": str(d.get("first_publish_year") or "") or None,
                "authors": join_authors(d.get("author_name") or []),
            }
        return None


def find_details(fetcher, book):
    """Waterfall: Google Books by ISBN, Google Books by title, Open Library by
    ISBN, Open Library by title. Stops once it has a cover. Also fills in an
    author for books that arrived without one (print orders)."""
    title, isbn = search_title(book["title"]), book.get("isbn") or ""
    author = first_author(book["author"])
    steps = []
    if isbn:
        def by_isbn():
            hit = fetcher.google(f"isbn:{isbn}")
            if hit and hit.get("title"):
                hit["isbn_title"] = hit["title"]  # an exact match, safe to use as the title
            return hit
        steps.append(by_isbn)
    q = f'intitle:"{title}"' + (f' inauthor:"{author}"' if author else "")
    steps.append(lambda: fetcher.google(q))
    if isbn:
        steps.append(lambda: fetcher.openlibrary_isbn(isbn))
    steps.append(lambda: fetcher.openlibrary_search(title, author))

    found, errors = {}, []
    for step in steps:
        try:
            hit = step()
        except Exception as e:
            errors.append(str(e))
            continue
        if not hit:
            continue
        for k, v in hit.items():
            if v and not found.get(k):
                found[k] = v
        if found.get("cover"):
            break
    if errors and len(errors) == len(steps):
        raise RuntimeError("; ".join(errors[:2]))
    return found


def cache_key(book):
    return f"{book['title'].lower()}|{book['author'].lower()}|{book.get('isbn') or ''}"


def load_cache(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_cache(path, cache):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, path)
