"""Your Audible library, through Audible's own (unofficial) app API.

Sign-in happens on Amazon's real sign-in page, in your browser. Your password
goes to Amazon, never to this script. Amazon then treats this script like a
new Audible app: it shows up under "Your Devices" on your Amazon account.
Unless you ask us to keep the sign-in, we remove that device again as soon
as your library has been read.

Needs one extra package:  python3 -m pip install audible
"""

import os
import re
import webbrowser

from .common import new_book, join_authors

AUTH_DIR = os.path.join(os.path.expanduser("~"), ".candlelight-bookshelf")
AUTH_FILE = os.path.join(AUTH_DIR, "audible_auth.json")

MARKETPLACES = {
    "us": "United States", "uk": "United Kingdom", "ca": "Canada", "au": "Australia",
    "de": "Germany", "fr": "France", "it": "Italy", "es": "Spain",
    "in": "India", "jp": "Japan", "br": "Brazil",
}


class AudibleError(Exception):
    pass


def package_available():
    try:
        import audible  # noqa: F401
        return True
    except ImportError:
        return False


def has_saved_sign_in():
    return os.path.exists(AUTH_FILE)


def _login_url_callback(url):
    print()
    print("  Opening Amazon's sign-in page in your browser.")
    print("  If it doesn't open, copy this address into your browser:")
    print()
    print("  " + url)
    print()
    print("  Sign in as usual (you may be asked twice, and for a code).")
    print("  When you're done the browser shows a \"Page not found\" error.")
    print("  That's expected. Copy the whole address from the address bar")
    print("  and paste it here.")
    print()
    try:
        webbrowser.open(url)
    except Exception:
        pass
    while True:
        pasted = input("  Address after sign-in: ").strip()
        if pasted.startswith("http"):
            return pasted
        print("  That doesn't look like an address. It should start with https://")


def sign_in(locale):
    import audible
    try:
        return audible.Authenticator.from_login_external(
            locale=locale, login_url_callback=_login_url_callback)
    except Exception as e:
        raise AudibleError(f"Audible sign-in didn't work: {e}")


def load_saved():
    import audible
    try:
        auth = audible.Authenticator.from_file(AUTH_FILE)
        auth.refresh_access_token()
        return auth
    except Exception:
        return None


def save(auth):
    os.makedirs(AUTH_DIR, exist_ok=True)
    try:
        os.chmod(AUTH_DIR, 0o700)
    except OSError:
        pass
    auth.to_file(AUTH_FILE, encryption=False)
    try:
        os.chmod(AUTH_FILE, 0o600)
    except OSError:
        pass


def forget():
    """Remove the saved sign-in and the device it registered."""
    if not has_saved_sign_in():
        return "No saved Audible sign-in."
    msg = "Removed the saved Audible sign-in."
    if package_available():
        auth = load_saved()
        if auth:
            try:
                auth.deregister_device()
                msg += " This computer is no longer listed as an Audible device."
            except Exception:
                msg += " (Couldn't reach Amazon to remove the device; you can remove it under Your Devices.)"
    os.remove(AUTH_FILE)
    return msg


def _strip_html(text):
    if not text:
        return None
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip() or None


def item_to_book(it):
    if (it.get("content_type") or "").lower() == "podcast":
        return None
    if (it.get("content_delivery_type") or "") in ("PodcastParent", "PodcastEpisode", "PodcastSeason"):
        return None
    title = it.get("title")
    if not title:
        return None
    authors = [a.get("name", "") for a in it.get("authors") or [] if isinstance(a, dict)]
    images = it.get("product_images") or {}
    cover = images.get("500") or (next(iter(images.values())) if images else None)
    minutes = it.get("runtime_length_min")
    minutes = int(minutes) if isinstance(minutes, (int, float)) and minutes > 0 else None
    year = (it.get("release_date") or it.get("issue_date") or "")[:4]
    return new_book(
        title, join_authors(authors),
        asin=it.get("asin", ""),
        cover=cover,
        minutes=minutes,
        year=year if year.isdigit() else None,
        description=_strip_html(it.get("publisher_summary") or it.get("merchandising_summary")),
        formats=["audible"], sources=["audible"],
    )


def fetch_library(auth, page_size=1000):
    import audible
    books, page = [], 1
    with audible.Client(auth=auth) as client:
        while True:
            resp = client.get(
                "1.0/library",
                num_results=page_size,
                page=page,
                response_groups="contributors,media,product_attrs,product_desc,series",
                image_sizes="500",
            )
            items = resp.get("items", []) if isinstance(resp, dict) else []
            for it in items:
                b = item_to_book(it)
                if b:
                    books.append(b)
            if len(items) < page_size:
                break
            page += 1
    return books


def import_library(locale="us", remember=False, log=print):
    """Sign in (or reuse a saved sign-in), read the library, and clean up.
    Returns the books."""
    if not package_available():
        raise AudibleError("Audible needs one extra package. Install it with:\n"
                           "    python3 -m pip install audible")
    auth, from_saved = None, False
    if has_saved_sign_in():
        auth = load_saved()
        from_saved = auth is not None
        if from_saved:
            log("  Using your saved Audible sign-in.")
        else:
            log("  The saved Audible sign-in has expired. Signing in again.")
    if auth is None:
        auth = sign_in(locale)

    try:
        books = fetch_library(auth)
    finally:
        if from_saved:
            save(auth)  # keep refreshed tokens
        elif remember:
            save(auth)
            log(f"  Sign-in saved to {AUTH_FILE}")
            log("  Run with --audible-forget to remove it.")
        else:
            try:
                auth.deregister_device()
                log("  Signed out. This computer is no longer listed as an Audible device.")
            except Exception:
                log("  Couldn't sign out cleanly. You can remove the device under")
                log("  Amazon > Account > Your Devices (it's named like an Audible app).")
    return books
