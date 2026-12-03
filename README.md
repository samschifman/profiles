# profiles

Sam Schifman's digital business card, published at <https://samschifman.com>.

Each profile is one card at its own address:

| Profile | Address | Data File |
|---|---|---|
| General | `https://samschifman.com/` | `profiles/general.yml` |
| Work | `https://samschifman.com/work/` | `profiles/work.yml` |

The work address is generic on purpose. When the job changes, edit
`profiles/work.yml` and the address, QR code, and NFC cards keep working.

## Change Something

1. Edit a YAML file (see the map below).
2. Preview it:

   ```bash
   python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # first time only
   .venv/bin/python build.py
   python3 -m http.server 8766 --directory dist
   ```

   Then open <http://localhost:8766/>.
3. Commit and push to `main`. GitHub Actions builds and publishes the site.

## Where Things Live

| Path | What It Holds |
|---|---|
| `site.yml` | Your name, the headshot, the site address, the optional analytics token |
| `profiles/*.yml` | One file per profile: title, banner, contact details, buttons, jobs, featured items |
| `content/library.yml` | Shared links, talks, posts, and papers, defined once and pulled into profiles by key |
| `static/img/` | Images, already sized for the web |
| `static/papers/` | PDFs hosted on the site and linked from the library |
| `backups/` | Copies of pieces hosted elsewhere, kept in case they go offline. Not published |
| `templates/` | The page layout, styles, and the small share-sheet script |
| `build.py` | Turns all of the above into `dist/` |

## Placeholders

Any value containing `TODO` is a placeholder. A normal build lists them and
outlines the unfinished buttons on the page with a dashed orange line.

The deploy runs `build.py --strict`, which fails while a placeholder remains.
A failed deploy leaves the live site exactly as it was, so a half-filled
profile is never published.

To hide a button instead of filling it in, delete its line: no `phone` hides
Text and Call, no `booking_url` hides Book a Meeting.

## Profiles

- **Add one:** copy `profiles/_example.yml`, drop the underscore, set `path`.
  Files that start with `_` are skipped.
- **Draft:** `draft: true` keeps a profile out of the published site. Preview
  drafts with `build.py --drafts`.
- **Root:** exactly one profile has `path: ""`. That one is the home page.

## Shared Content

`content/library.yml` holds three lists:

- `links`: social links such as LinkedIn and YouTube.
- `items`: one talk, post, paper, or project each.
- `sections`: named groups of items.

A profile pulls from them by key, and can mix in items of its own:

```yaml
featured:
  items:
    - agentic-fhir                 # from the library
    - title: Only on This Profile  # written out here
      note: Where it lives
      kind: post                   # video | post | paper | project
      url: https://example.com/
more:
  sections:
    - talks                        # a whole library section
    - title: Only on This Profile
      items: [carewright]
```

The card shows at most three featured items. Everything under `more` goes on a
separate page linked from the card.

An item can have a thumbnail: put an image about 320 pixels wide in
`static/img/` and add `image: file-name.webp` to the item.

An item can also be a file hosted on this site instead of a link elsewhere.
Put the file in `static/papers/` and use `file:` in place of `url:`:

```yaml
  my-paper:
    title: The Title
    note: White paper, 2023
    kind: paper
    file: papers/my-paper.pdf      # served at https://samschifman.com/papers/my-paper.pdf
```

The build adds the file type and size to the note, so a visitor on a phone
knows what a tap will download.

## Images

Speed matters, so every image is pre-sized. The page needs:

| File | Size | Used For |
|---|---|---|
| `headshot-192.webp`, `headshot-288.webp` | 192 and 288 px square | The photo on the card |
| `headshot-640.jpg` | 640 px square | Link previews in Messages, Slack, and so on |
| `headshot-vcard.jpg` | 320 px square | The photo inside the contact file |
| `<name>-360.webp`, `<name>-540.webp` | 360x280 and 540x420 | An `art` banner |
| a logo, SVG preferred | any | A `logo` banner or a job row |

Originals stay out of Git in `working/assets/`. The current files were made
with ImageMagick and `cwebp`:

```bash
# headshot: square crop around the face, then each size
magick original.jpg -crop 4480x4480+0+448 +repage -strip square.png
magick square.png -resize 288x288 -unsharp 0x0.6+0.5+0 -quality 80 -define webp:method=6 headshot-288.webp
magick square.png -resize 192x192 -unsharp 0x0.6+0.5+0 -quality 80 -define webp:method=6 headshot-192.webp
magick square.png -resize 640x640 -sampling-factor 4:2:0 -interlace JPEG -quality 84 headshot-640.jpg
magick square.png -resize 320x320 -sampling-factor 4:2:0 -quality 80 headshot-vcard.jpg
```

## Contact Files

Each profile gets a vCard 3.0 file next to its page, for example
`/work/sam-schifman.vcf`. Add Contact links to it. The build writes it from the
`contact` block, the profile address, and the social links, and embeds the photo.

## QR Codes and NFC Cards

Every build prints the exact addresses and writes print-ready QR codes:

| Profile | QR Code File | Write This to an NFC Card (One NDEF URL Record) |
|---|---|---|
| General | `dist/qr/general.png`, `.svg` | `https://samschifman.com/?src=nfc` |
| Work | `dist/qr/work.png`, `.svg` | `https://samschifman.com/work/?src=nfc` |

QR codes point at the same address with `?src=qr`. Keep the trailing slash in
`/work/`: without it the server answers with a redirect first, which is slower.

The Share button on each card shows the same QR code on screen.

## Analytics (Optional)

Paste a Cloudflare Web Analytics token into `cloudflare_analytics_token` in
`site.yml`. Leave it empty to load no analytics at all.

## Test on a Phone After Publishing

- iPhone, Safari: tap Add Contact. A contact preview should open. Scroll to the
  bottom and tap Create New Contact.
- Android, Chrome: tap Add Contact. The file downloads; open it to import.
- Both: open the Share button, scan the QR code from a second phone.
- Both: tap an NFC card and check the card opens.
