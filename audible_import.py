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
import sys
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


CODE_MARK = "openid.oa2.authorization_code="


def read_clipboard():
    """The address Amazon sends you back to is long (often 1,500+ characters).
    A Mac terminal refuses lines over 1,024 and just beeps, so we read it from
    the clipboard instead of asking for a paste."""
    import subprocess
    commands = {
        "darwin": [["pbpaste"]],
        "win32": [["powershell", "-NoProfile", "-Command", "Get-Clipboard"]],
    }.get(sys.platform, [["wl-paste", "--no-newline"], ["xclip", "-selection", "clipboard", "-o"],
                         ["xsel", "--clipboard", "--output"]])
    for cmd in commands:
        try:
            out = subprocess.run(cmd, capture_output=True, timeout=5)
            if out.returncode == 0:
                return out.stdout.decode("utf-8", "replace").strip()
        except (OSError, subprocess.SubprocessError):
            continue
    return ""


def _enable_long_input():
    # With readline loaded, input() reads keys itself instead of through the
    # terminal's line buffer, so a long paste works too.
    try:
        import readline  # noqa: F401
    except ImportError:
        pass


def _login_url_callback(url):
    _enable_long_input()
    print()
    print("  Opening Amazon's sign-in page in your browser.")
    print("  If it doesn't open, copy this address into your browser:")
    print()
    print("  " + url)
    print()
    print("  Sign in as usual (you may be asked twice, and for a code).")
    print("  When you're done the browser shows a \"Page not found\" error.")
    print("  That's expected. Copy the whole address from the address bar,")
    print("  then come back here and just press Enter. No need to paste:")
    print("  the address is too long for some terminals, so it's read from")
    print("  your clipboard.")
    print()
    try:
        webbrowser.open(url)
    except Exception:
        pass
    while True:
        try:
            typed = input("  Copied it? Press Enter: ").strip()
            no_keyboard = False
        except EOFError:
            typed, no_keyboard = "", True
        # A file holding the address, for when nothing else works.
        path = os.path.expanduser(typed.strip('"').strip("'")) if typed and not typed.startswith("http") else ""
        if path and os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                typed = f.read().strip()
        clip = read_clipboard()
        for candidate in (typed, clip):
            if candidate.startswith("http") and CODE_MARK in candidate:
                print("  Got it.")
                return candidate
        if no_keyboard:
            raise AudibleError("No sign-in address received.")
        if not clip:
            print("  Couldn't read your clipboard. Paste the address here instead,")
            print("  or save it to a text file and type that file's name.")
        elif clip.startswith("http"):
            print("  Your clipboard has an address, but not the one from after sign-in.")
            print("  It should contain \"maplanding\" and be very long. Copy the address")
            print("  from the \"Page not found\" tab and press Enter again.")
        else:
            print("  Your clipboard doesn't hold an address yet. Copy the whole address")
            print("  from the \"Page not found\" tab and press Enter again.")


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
