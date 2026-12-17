# Candlelight Bookshelf

A wooden bookshelf for the books you read on a Kindle, hear on Audible, or bought years ago and lent to someone who never gave them back. Point a projector at a wall, light the (virtual) candle, and let visitors browse your library the way they used to.

![The bookshelf](docs/screenshot.png)

## Why

Bookshelves used to be social. Someone came over, wandered to your shelves, pulled something down and asked about it. Then our libraries moved into e-readers and phones, and the shelves went quiet.

This puts them back. It's one HTML page plus a script that gathers your books from wherever they live.

## Quick start

You need Python 3.8 or newer.

1. **Get the code.** Click **Code → Download ZIP** on GitHub and unzip it, or `git clone` it.
2. **Run the script** in that folder and answer its questions:
   ```
   python3 find_books.py
   ```
   On Windows, use `py` instead of `python3`.
3. **Open `index.html`** in your browser.

The script asks about each source in turn. Every one is optional, and only Audible asks you to sign in. When it's done it prints a one-line command that repeats the same run without the questions.

Want to see it first? `python3 find_books.py examples/sample_goodreads_export.csv`

## Where your books come from

| Source | Sign-in? | How |
| --- | --- | --- |
| Goodreads | No | Your library export file |
| Audible | **Yes, optional** | Amazon's own sign-in page, in your browser |
| Kindle | No | The Kindle app on your computer, or a bookmark that saves your list |
| Print books from Amazon | No | Amazon's "Request your data" export |
| Anything else | No | A text file, one `Title | Author` per line |

A book you own in more than one form shows up once. Tap it and you'll see *Kindle · Audible · Print*.

### Goodreads

**My Books → Import and export → Export Library.** Put the CSV in this folder. By default the shelf shows your `read` and `currently-reading` shelves. Use `--all-shelves` to include `to-read` too.

### Audible (optional sign-in)

Audible is the only source that needs your Amazon account, and it's entirely up to you. Here's what happens if you say yes:

- **Your password goes to Amazon, not to this script.** The script opens Amazon's real sign-in page in your browser. You sign in there, two-step code and all.
- **When you finish, the browser shows a "Page not found" error.** That's normal. Copy the address from the address bar, go back to the script, and press Enter. The script reads the address from your clipboard, because it's too long for a Mac terminal to accept as a paste (the terminal just beeps). That address carries a one-time pass, not your password.
- **Amazon treats the script like a new Audible app** while it reads your library, so it appears under *Your Devices* on your Amazon account.
- **Afterward it signs out and removes that device.** Nothing is saved.
- **If you'd rather not sign in every time,** choose "stay signed in" (or pass `--remember-audible`). The sign-in is then saved in your home folder at `~/.candlelight-bookshelf/audible_auth.json`, readable only by you on a Mac or Linux, and never inside this project. `python3 find_books.py --audible-forget` deletes it and removes the device.

Audible needs one extra package. The script offers to install it, or you can do it yourself:
```
python3 -m pip install audible
```
That's [mkb79/Audible](https://github.com/mkb79/Audible) (Python 3.10 or newer), an unofficial library that talks to Audible the way the phone app does. Other stores: `--audible-market uk` (also `ca au de fr it es in jp br`).

### Kindle (no sign-in)

Amazon blocks scripts that ask for your Kindle library directly, so there are two ways around that, and neither involves giving this script your password.

**The Kindle app.** If the Kindle app is installed on your computer and synced, the script finds its library file by itself (`--kindle-app`). This works with Kindle for PC, the Microsoft Store Kindle app, Kindle Classic on the Mac, and, on a best-effort basis, the current Mac app. Amazon doesn't document these files.

**A bookmark.** Open `tools/kindle-export.html` in your browser. It gives you a bookmark to drag onto your bookmarks bar. Click it while you're on your Kindle library at read.amazon.com and it saves `kindle_library.json` to your Downloads folder. It runs in your own browser, with your own sign-in, and nothing leaves your computer. The script finds that file in your Downloads folder by itself.

### Print books you bought on Amazon (no sign-in)

Amazon doesn't let scripts sign in to your order history, and it actively blocks the ones that try. It does let you download your data:

1. Go to **amazon.com/hz/privacy-central/data-requests/preview.html** and request **Your Orders**.
2. Confirm the email. The download usually arrives in a few days.
3. Give the script the zip (or the folder you unzipped it into).

You can also give the script just the order history file inside the export (`Order History.csv` or `Retail.OrderHistory.1.csv`).

The script keeps only books. Newer exports list each item's binding (Paperback, Hardcover...) in a "Department" column, which is how it tells books from phone chargers. Audiobooks on CD come along too, shown as *Audio CD*. Older exports lack that column, so there it goes by the ISBN Amazon uses as the product code for print books. Order exports don't include authors, so the script looks those up, along with a cleaner title, by ISBN.

### Leaving things off

Amazon files notebooks and sketch pads under "Paperback", and a shared household account brings in everyone's books. To leave something off the shelf, list it in `skip_books.txt` next to the script: one line per title, any part of the title, in any case (an exact ISBN or ASIN works too). See `examples/skip_books.txt`.

## Options

| Option | What it does |
| --- | --- |
| *(no options)* | Ask about each source, step by step |
| `FILES...` | Any mix of Goodreads CSV, `kindle_library.json`, Kindle app file, Amazon export zip or folder, text list |
| `--audible` | Include Audible (signs in through your browser) |
| `--remember-audible` | Stay signed in to Audible for next time |
| `--audible-forget` | Remove the saved Audible sign-in and its device, then exit |
| `--audible-market uk` | Your Audible store, if not the US |
| `--kindle-app` | Read the Kindle app's library on this computer |
| `--owner "Brian's"` | Puts your name on the brass plaque: *Brian's Library* |
| `--shelf read` | Only this Goodreads shelf. Repeat it for more than one |
| `--all-shelves` | Every Goodreads shelf, `to-read` too |
| `--skip FILE` | Titles to leave off. Default: `skip_books.txt` next to the script, if it exists |
| `--no-covers` | Skip the cover lookups. The page looks covers up when you tap a book |
| `--refresh` | Ignore saved lookups and look everything up again |
| `-o FILE` | Write somewhere other than `books.js` |

## Using it

- **Drag** sideways (or scroll, or use the arrow keys) to browse.
- **Tap a book** to see its cover, year, length, your rating, where you own it, and a description.
- **Press F** for full screen. That's the projector mode.

### On a TV

Open `index.html` in the TV's web browser (or host it with GitHub Pages, below, and open that address). Then browse with the remote:

| Button | Does |
| --- | --- |
| Arrows | Move a glowing highlight from book to book. Left and right run through the books in order, from one shelf onto the next |
| OK | Open the highlighted book |
| Left / Right, with a book open | Flip to the previous or next book |
| Up / Down, with a book open | Scroll a long description |
| Back | Close the book |
| Channel up / down | Jump ten books |

This works with plain arrow-button remotes (Samsung, LG, Android TV, Fire TV) as long as the browser passes the arrows to the page. If yours moves an on-screen cursor instead, use the cursor to click books, or cast the shelf from a laptop. Pointer remotes like LG's Magic Remote work like a mouse, and moving the pointer turns the highlight off until you press an arrow again. A computer keyboard works the same way, with Enter and Esc.

The shelf sizes itself to the part of the screen you can actually see, so it still fits when a TV browser zooms in or shows its toolbar over the page. On a Fire TV remote, **Play/Pause** switches full screen on and off, if Silk passes that button to the page.

Books are sorted by the author's last name, then title. Spine thickness comes from the page count (or the listening time, for audiobooks), so *Cryptonomicon* looks like *Cryptonomicon*.

## How covers are found

Audible and Kindle books arrive with Amazon's own cover. For the rest the script tries, in order, until something works:

1. Google Books, by ISBN
2. Google Books, by title and author (series tags like "(The Dresden Files, #15)" are stripped first)
3. Open Library, by ISBN
4. Open Library, by title and author

Lookups are saved in `covers_cache.json`, so the next run only looks up new books. Books with no cover anywhere get a cloth-bound card in the spine's colors. If Google Books starts refusing requests, get a free API key and set `GOOGLE_BOOKS_API_KEY`.

## What's stored, and where

| What | Where | Committed to git? |
| --- | --- | --- |
| Your book list, ratings included | `books.js` | No (in `.gitignore`) |
| Saved cover lookups | `covers_cache.json` | No |
| Your Kindle list, Goodreads and Amazon exports | wherever you put them | No (in `.gitignore`) |
| Audible sign-in, only if you chose to stay signed in | `~/.candlelight-bookshelf/` | Never in the project folder |
| Your Amazon password | Nowhere. This script never sees it | |

## Putting your shelf online

To publish your shelf, remove `books.js` from `.gitignore`, commit it, and turn on GitHub Pages (**Settings → Pages → Deploy from branch**). It will be at `https://<your-account>.github.io/candlelight-bookshelf/`. Remember that `books.js` includes your ratings.

## A word about Amazon

Audible, Kindle and Amazon don't offer a public way to read your own library. The Audible library and the Kindle bookmark use the same unofficial routes Amazon's own apps and web pages use. That's how most tools like this work, but Amazon can change them without warning, and automated access may not be what Amazon's terms have in mind. You're only reading your own library, the script is polite about it, and the data export is fully official. Still, use it knowing that.

## Files

| File | |
| --- | --- |
| `index.html` | The bookshelf. Everything visual lives here |
| `find_books.py` | Asks where your books are and builds `books.js` |
| `shelf/` | The readers for each source, merging, cover lookups |
| `tools/kindle-export.html` | The "Save my Kindle list" bookmark |
| `examples/` | A sample Goodreads export, a sample text list and a sample skip list |

## License

MIT. Fork it, change the wood, add a cat. See [LICENSE](LICENSE). The optional `audible` package is a separate project under its own license (AGPL-3.0). It isn't included here; you install it yourself if you want Audible.
