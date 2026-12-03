#!/usr/bin/env python3
"""Build the profile site into dist/.

    python build.py            local preview build; placeholders are listed and marked on the page
    python build.py --drafts   also build profiles marked "draft: true"
    python build.py --strict   what the deploy runs: any placeholder or problem fails the build

Inputs:  site.yml, profiles/*.yml, content/library.yml, templates/, static/img/
Outputs: one page, one contact file (.vcf) and one QR code per profile.
"""
from __future__ import annotations

import argparse
import base64
import datetime
import gzip
import re
import shutil
import sys
from pathlib import Path
from urllib.parse import quote

import segno
import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from markupsafe import Markup

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
STATIC = ROOT / "static"
IMG = STATIC / "img"
TEMPLATES = ROOT / "templates"

INLINE_BANNER = 4096         # a banner logo this small is embedded in the page: it is the first thing drawn
INLINE_SMALL = 1536          # other images are embedded only when tiny; larger ones are fetched as files
# Addresses a profile may not use: the folders the build writes itself.
RESERVED_PATHS = {"qr", "more"} | {d.name for d in STATIC.iterdir() if d.is_dir()}
ITEM_KINDS = {"video", "post", "paper", "project"}
SOCIAL_ICONS = {"linkedin", "youtube", "link"}
MIME = {".svg": "image/svg+xml", ".webp": "image/webp", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


class Report:
    """Collects placeholders (TODO values) and problems, each with where to fix it."""

    def __init__(self) -> None:
        self.todos: list[str] = []       # values that still say TODO; block publishing
        self.problems: list[str] = []    # mistakes in the data; block publishing
        self.notes: list[str] = []       # worth knowing, never blocks

    def note(self, message: str) -> None:
        if message not in self.notes:
            self.notes.append(message)

    def todo(self, where: str) -> None:
        if where not in self.todos:
            self.todos.append(where)

    def problem(self, message: str) -> None:
        if message not in self.problems:
            self.problems.append(message)


def is_todo(value) -> bool:
    return isinstance(value, str) and "TODO" in value


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def load_yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def minify_css(css: str) -> str:
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"\s+", " ", css)
    css = re.sub(r"\s*([{};,>])\s*", r"\1", css)
    css = re.sub(r":\s+", ":", css)
    return css.replace(";}", "}").strip()


# ---------------------------------------------------------------- images

def image_ref(name: str, where: str, report: Report, inline_limit: int = INLINE_SMALL) -> dict:
    """A reference to static/img/<name>: embedded when small, a /img/ URL otherwise."""
    path = IMG / name
    if not path.is_file():
        report.problem(f"{where}: image static/img/{name} does not exist")
        return {"src": "", "width": None, "height": None}
    data = path.read_bytes()
    ref = {"src": f"/img/{name}", "width": None, "height": None}
    if path.suffix == ".svg":
        text = data.decode("utf-8", "replace")
        m = re.search(r'viewBox="[\d.\-]+[ ,]+[\d.\-]+[ ,]+([\d.]+)[ ,]+([\d.]+)"', text)
        if m:
            ref["width"], ref["height"] = round(float(m.group(1))), round(float(m.group(2)))
        if len(data) <= inline_limit:
            # Percent-encoded text compresses far better than base64.
            ref["src"] = "data:image/svg+xml," + quote(re.sub(r">\s+<", "><", text.strip()), safe="/:=,;.-_()!*")
    elif len(data) <= inline_limit and path.suffix in MIME:
        ref["src"] = f"data:{MIME[path.suffix]};base64,{base64.b64encode(data).decode()}"
    return ref


def require_image(name: str, where: str, report: Report) -> str:
    if not (IMG / name).is_file():
        report.problem(f"{where}: image static/img/{name} does not exist")
    return f"/img/{name}"


# ---------------------------------------------------------------- links and items

def link(value, where: str, report: Report, prefix: str = "") -> dict | None:
    """None when the field is absent; a placeholder link when it still says TODO."""
    if value is None or value == "":
        return None
    if is_todo(value):
        report.todo(where)
        return {"href": "#", "todo": True}
    return {"href": prefix + str(value).strip(), "todo": False}


def hosted_file(name: str, where: str, report: Report) -> dict:
    """A file this site hosts itself, such as static/papers/x.pdf, served at /papers/x.pdf."""
    path = STATIC / name
    if not path.is_file():
        report.problem(f"{where}: file static/{name} does not exist")
        return {"href": "#", "todo": True, "label": ""}
    size = path.stat().st_size
    pretty = f"{size / 1_000_000:.1f} MB" if size >= 950_000 else f"{max(1, round(size / 1000))} KB"
    return {"href": "/" + quote(name), "todo": False, "label": f"{path.suffix[1:].upper()}, {pretty}"}


def resolve_item(entry, library: dict, where: str, report: Report) -> dict | None:
    """An item is a key into content/library.yml, or a mapping written out in place."""
    if isinstance(entry, str):
        raw = (library.get("items") or {}).get(entry)
        if raw is None:
            report.problem(f"{where}: no item named '{entry}' in content/library.yml")
            return None
        where = f"content/library.yml: items.{entry}"
    elif isinstance(entry, dict):
        raw = entry
    else:
        report.problem(f"{where}: an item must be a library key or a mapping")
        return None

    title = raw.get("title")
    if not title:
        report.problem(f"{where}: item has no title")
        return None
    if is_todo(title):
        report.todo(f"{where}.title")
    kind = raw.get("kind", "post")
    if kind not in ITEM_KINDS:
        report.problem(f"{where}: kind '{kind}' is not one of {', '.join(sorted(ITEM_KINDS))}")
        kind = "post"
    note = raw.get("note", "")
    if raw.get("file"):
        # Hosted here. Say what a tap will download, since some papers are several megabytes.
        target = hosted_file(raw["file"], f"{where}.file", report)
        if target["label"]:
            note = f"{note} ({target['label']})" if note else target["label"]
    else:
        target = link(raw.get("url"), f"{where}.url", report)
    if target is None:
        report.problem(f"{where}: item has neither a url nor a file")
        target = {"href": "#", "todo": True}
    return {
        "title": title,
        "note": note,
        "kind": kind,
        "href": target["href"],
        "todo": target["todo"],
        "image": require_image(raw["image"], f"{where}.image", report) if raw.get("image") else None,
    }


def resolve_items(entries, library: dict, where: str, report: Report) -> list[dict]:
    items = [resolve_item(e, library, f"{where}[{i + 1}]", report) for i, e in enumerate(entries or [])]
    return [it for it in items if it]


def resolve_social(entry, library: dict, where: str, report: Report) -> dict | None:
    if isinstance(entry, str):
        raw = (library.get("links") or {}).get(entry)
        if raw is None:
            report.problem(f"{where}: no link named '{entry}' in content/library.yml")
            return None
        where = f"content/library.yml: links.{entry}"
    else:
        raw = entry
    icon = raw.get("icon", "link")
    if icon not in SOCIAL_ICONS:
        report.problem(f"{where}: icon '{icon}' is not one of {', '.join(sorted(SOCIAL_ICONS))}")
        icon = "link"
    target = link(raw.get("url"), f"{where}.url", report)
    if target is None:
        report.problem(f"{where}: link has no url")
        return None
    return {"label": raw.get("label", "Link"), "icon": icon, **target}


# ---------------------------------------------------------------- contact file (vCard 3.0)

def vcard_text(value: str) -> str:
    """Escape a text value: backslash, newline, comma and semicolon."""
    return (
        str(value).replace("\\", "\\\\").replace("\r\n", "\n").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")
    )


def vcard_fold(line: str) -> list[str]:
    """Fold a line to 75 octets. Continuation lines start with one space."""
    data = line.encode("utf-8")
    if len(data) <= 75:
        return [line]
    parts, start, limit = [], 0, 75
    while start < len(data):
        end = min(start + limit, len(data))
        while end < len(data) and (data[end] & 0xC0) == 0x80:   # never split a UTF-8 character
            end -= 1
        parts.append(("" if not parts else " ") + data[start:end].decode("utf-8"))
        start, limit = end, 74
    return parts


def build_vcard(person: dict, card: dict, photo: Path | None) -> bytes:
    lines = [
        "BEGIN:VCARD",
        "VERSION:3.0",
        f"N:{vcard_text(person['family_name'])};{vcard_text(person['given_name'])};;;",
        f"FN:{vcard_text(person['name'])}",
    ]
    if card.get("organization"):
        lines.append(f"ORG:{vcard_text(card['organization'])}")
    if card.get("job_title"):
        lines.append(f"TITLE:{vcard_text(card['job_title'])}")
    if card.get("email"):
        lines.append(f"EMAIL;TYPE=INTERNET:{vcard_text(card['email'])}")
    if card.get("phone"):
        lines.append(f"TEL;TYPE=CELL:{vcard_text(card['phone'])}")
    lines.append(f"URL:{card['url']}")
    # Extra links carry a label. iPhone shows the label; other phones keep the link.
    for n, (label, url) in enumerate(card.get("links", []), start=1):
        lines.append(f"item{n}.URL:{url}")
        lines.append(f"item{n}.X-ABLabel:{vcard_text(label)}")
    if card.get("note"):
        lines.append(f"NOTE:{vcard_text(card['note'])}")
    if photo is not None:
        lines.append("PHOTO;ENCODING=b;TYPE=JPEG:" + base64.b64encode(photo.read_bytes()).decode())
    lines.append("REV:" + datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    lines.append("END:VCARD")

    folded = [part for line in lines for part in vcard_fold(line)]
    data = ("\r\n".join(folded) + "\r\n").encode("utf-8")
    check_vcard(data)
    return data


def check_vcard(data: bytes) -> None:
    """Guard the format rules that phones are strict about."""
    assert data.startswith(b"BEGIN:VCARD\r\nVERSION:3.0\r\n") and data.endswith(b"END:VCARD\r\n")
    assert b"\n" not in data.replace(b"\r\n", b""), "contact file has a bare line feed"
    for line in data.split(b"\r\n"):
        assert len(line) <= 75, "contact file has a line longer than 75 octets"


# ---------------------------------------------------------------- profiles

def load_profiles(include_drafts: bool, report: Report) -> dict[str, dict]:
    profiles: dict[str, dict] = {}
    seen_paths: dict[str, str] = {}
    for file in sorted((ROOT / "profiles").glob("*.yml")):
        if file.name.startswith("_"):
            continue
        raw = load_yaml(file)
        if raw.get("draft") and not include_drafts:
            print(f"  skipped {file.name} (draft)")
            continue
        pid = file.stem
        path = str(raw.get("path") or "").strip("/")
        if path and not re.fullmatch(r"[a-z0-9][a-z0-9\-]*", path):
            report.problem(f"profiles/{file.name}: path '{path}' may only use lowercase letters, digits and hyphens")
        if path in RESERVED_PATHS:
            report.problem(f"profiles/{file.name}: path '{path}' is reserved")
        if path in seen_paths:
            report.problem(f"profiles/{file.name}: path '{path}' is already used by {seen_paths[path]}")
        seen_paths[path] = file.name
        raw["_id"], raw["_file"], raw["_path"] = pid, f"profiles/{file.name}", path
        raw["_href"] = f"/{path}/" if path else "/"
        profiles[pid] = raw
    if "" not in seen_paths:
        report.problem('no profile has path "" , so the site root would be empty')
    return profiles


def prepare_profile(raw: dict, profiles: dict, site: dict, library: dict, report: Report) -> dict:
    src = raw["_file"]
    base_url = site["base_url"].rstrip("/")
    person = site["person"]
    url = base_url + raw["_href"]
    p: dict = {"id": raw["_id"], "href": raw["_href"], "url": url, "url_display": url.split("://", 1)[1].rstrip("/")}

    p["title"] = raw.get("title", "")
    if not p["title"]:
        report.problem(f"{src}: title is missing")
    elif is_todo(p["title"]):
        report.todo(f"{src}: title")

    p["about"] = raw.get("about", "")
    p["about_todo"] = is_todo(p["about"])
    if p["about_todo"]:
        report.todo(f"{src}: about")

    # banner
    b = raw.get("banner") or {}
    kind = b.get("kind")
    if kind == "art":
        name = b.get("image", "")
        small, large = f"{name}-360.webp", f"{name}-540.webp"
        p["banner"] = {
            "kind": "art", "alt": b.get("alt", ""),
            "src": require_image(small, f"{src}: banner.image", report),
            "srcset": f"/img/{small} 2x, {require_image(large, f'{src}: banner.image', report)} 3x",
            "theme": "#131935",
        }
        if b.get("url"):
            report.note(f"{src}: banner.url is only used on logo banners, so it is ignored here")
    elif kind == "logo":
        ref = image_ref(b.get("image", ""), f"{src}: banner.image", report, INLINE_BANNER)
        background = b.get("background", "#151515")
        p["banner"] = {"kind": "logo", "alt": b.get("alt", ""), "background": background, "theme": background, **ref}
        p["banner"]["link"] = link(b.get("url"), f"{src}: banner.url", report)   # optional: where a tap on the logo goes
    else:
        report.problem(f"{src}: banner.kind must be 'art' or 'logo'")
        p["banner"] = {"kind": "logo", "alt": "", "background": "#151515", "theme": "#151515", "src": "", "width": None, "height": None, "link": None}

    # contact details: on the page, and in the contact file
    c = raw.get("contact") or {}
    card = {"url": url, "links": []}
    for field in ("organization", "job_title", "note"):
        if is_todo(c.get(field)):
            report.todo(f"{src}: contact.{field}")
        elif c.get(field):
            card[field] = c[field]

    p["email"] = link(c.get("email"), f"{src}: contact.email", report, prefix="mailto:")
    if p["email"] is None:
        report.note(f"{src}: no contact.email, so Email is hidden and the contact file has no email")
    elif not p["email"]["todo"]:
        card["email"] = c["email"]

    p["phone"] = None
    phone = c.get("phone")
    if is_todo(phone):
        report.todo(f"{src}: contact.phone")
        p["phone"] = {"tel": "#", "sms": "#", "todo": True}
    elif not phone:
        report.note(f"{src}: no contact.phone, so Text and Call are hidden and the contact file has no number")
    else:
        digits = ("+" if str(phone).strip().startswith("+") else "") + re.sub(r"\D", "", str(phone))
        p["phone"] = {"tel": f"tel:{digits}", "sms": f"sms:{digits}", "todo": False}
        card["phone"] = str(phone).strip()

    website = link(c.get("website"), f"{src}: contact.website", report)
    if website and not website["todo"]:
        card["links"].append(("Website", website["href"]))

    p["booking"] = link(raw.get("booking_url"), f"{src}: booking_url", report)
    if p["booking"] is None:
        report.note(f"{src}: no booking_url, so Book a Meeting is hidden")

    p["socials"] = []
    for i, entry in enumerate(raw.get("socials") or []):
        s = resolve_social(entry, library, f"{src}: socials[{i + 1}]", report)
        if s:
            p["socials"].append(s)
            if not s["todo"]:
                card["links"].append((s["label"], s["href"]))

    # "Where I work"
    p["jobs"] = []
    for i, j in enumerate(raw.get("jobs") or []):
        where = f"{src}: jobs[{i + 1}]"
        if j.get("profile"):
            other = profiles.get(j["profile"])
            if other is None:
                report.problem(f"{where}: profile '{j['profile']}' does not exist or is a draft")
                continue
            target = {"href": other["_href"], "todo": False}
        else:
            target = link(j.get("url"), f"{where}.url", report) or {"href": "#", "todo": True}
        logo = image_ref(j["logo"], f"{where}.logo", report)["src"] if j.get("logo") else None
        p["jobs"].append({"name": j.get("name", ""), "note": j.get("note", ""), "logo": logo, "tile": j.get("tile", "#ffffff"), **target})

    # featured items and the "more" page
    f = raw.get("featured") or {}
    entries = resolve_items(f.get("items"), library, f"{src}: featured.items", report)
    if len(entries) > 3:
        report.problem(f"{src}: featured.items has {len(entries)} items; the card is designed for three at most")
    p["featured"] = {"title": f.get("title", "Worth Your Time"), "entries": entries}

    p["more"] = None
    m = raw.get("more") or {}
    if m.get("sections"):
        sections = []
        for i, sec in enumerate(m["sections"]):
            where = f"{src}: more.sections[{i + 1}]"
            if isinstance(sec, str):
                shared = (library.get("sections") or {}).get(sec)
                if shared is None:
                    report.problem(f"{where}: no section named '{sec}' in content/library.yml")
                    continue
                sec, where = shared, f"content/library.yml: sections.{sec}"
            entries = resolve_items(sec.get("items"), library, f"{where}.items", report)
            if entries:
                sections.append({"title": sec.get("title", ""), "entries": entries})
        if sections:
            label = m.get("label", "More")
            p["more"] = {"href": raw["_href"] + "more/", "label": label, "heading": m.get("heading") or re.sub(r"^All\s+", "", label), "sections": sections}

    # contact file and QR code
    photo = IMG / f"{person['photo']}-vcard.jpg"
    p["vcf_name"] = slugify(person["name"]) + ".vcf"
    p["vcf_href"] = raw["_href"] + p["vcf_name"]
    p["vcf"] = build_vcard(person, card, photo if photo.is_file() else None)
    p["qr_url"] = url + "?src=qr"
    p["nfc_url"] = url + "?src=nfc"
    p["qr"] = segno.make(p["qr_url"], error="m", micro=False)
    p["qr_svg"] = Markup(p["qr"].svg_inline(scale=1, border=0, dark="#14171d", omitsize=True, svgclass=None, lineclass=None))
    return p


# ---------------------------------------------------------------- output

def write(path: Path, content: str | bytes) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = content.encode("utf-8") if isinstance(content, str) else content
    path.write_bytes(data)
    return len(data)


def favicon(person: dict) -> str:
    initials = (person["given_name"][:1] + person["family_name"][:1]).upper()
    svg = (
        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'><rect width='32' height='32' rx='8' fill='#28439c'/>"
        f"<text x='16' y='22' font-family='system-ui,sans-serif' font-size='15' font-weight='700' text-anchor='middle' fill='#fff'>{initials}</text></svg>"
    )
    return "data:image/svg+xml," + quote(svg, safe="/:=,.-")


def main() -> int:
    ap = argparse.ArgumentParser(description="Build the profile site into dist/.")
    ap.add_argument("--strict", action="store_true", help="fail if any placeholder or problem remains (used by the deploy)")
    ap.add_argument("--drafts", action="store_true", help='also build profiles marked "draft: true"')
    args = ap.parse_args()

    report = Report()
    site = load_yaml(ROOT / "site.yml")
    library = load_yaml(ROOT / "content" / "library.yml")
    person = dict(site["person"])
    photo = person["photo"]
    person["photo_src"] = require_image(f"{photo}-192.webp", "site.yml: person.photo", report)
    person["photo_srcset"] = f"/img/{photo}-192.webp 2x, {require_image(f'{photo}-288.webp', 'site.yml: person.photo', report)} 3x"
    preview_image = site["base_url"].rstrip("/") + require_image(f"{photo}-640.jpg", "site.yml: person.photo", report)

    print("Building")
    raw_profiles = load_profiles(args.drafts and not args.strict, report)
    profiles = [prepare_profile(raw, raw_profiles, site, library, report) for raw in raw_profiles.values()]

    env = Environment(
        loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html"]),
        undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True,
    )
    shared = {
        "site": site, "person": person, "preview": not args.strict, "favicon": favicon(person),
        "css": Markup(minify_css((TEMPLATES / "site.css").read_text(encoding="utf-8"))),
        "js": Markup(re.sub(r"^\s*//.*\n", "", (TEMPLATES / "card.js").read_text(encoding="utf-8"), flags=re.M).strip()),
        "icons": Markup((TEMPLATES / "icons.svg").read_text(encoding="utf-8").strip()),
    }

    if DIST.exists():
        shutil.rmtree(DIST)
    for folder in sorted(d for d in STATIC.iterdir() if d.is_dir()):   # img/, papers/, ...
        shutil.copytree(folder, DIST / folder.name, ignore=shutil.ignore_patterns("*-vcard.jpg", ".*"))

    sizes = []
    for p in profiles:
        folder = DIST / p["href"].strip("/")
        description = p["about"] if p["about"] and not p["about_todo"] else f"{person['name']}, {p['title']}. Contact details and links."
        page = {"title": f"{person['name']}, {p['title']}", "description": description, "url": p["url"], "image": preview_image, "theme": p["banner"]["theme"], "noindex": False}
        html = env.get_template("profile.html").render(p=p, page=page, **shared)
        write(folder / "index.html", html)
        sizes.append((p["href"], html))
        write(folder / p["vcf_name"], p["vcf"])
        (DIST / "qr").mkdir(exist_ok=True)
        p["qr"].save(str(DIST / "qr" / f"{p['id']}.svg"), scale=10, border=4)
        p["qr"].save(str(DIST / "qr" / f"{p['id']}.png"), scale=20, border=4)
        if p["more"]:
            more_page = {**page, "title": f"{p['more']['heading']} | {person['name']}", "url": p["url"] + "more/", "theme": "#f4f5f7"}
            html = env.get_template("more.html").render(p=p, page=more_page, **shared)
            write(folder / "more" / "index.html", html)
            sizes.append((p["more"]["href"], html))

    not_found = {"title": f"Page Not Found | {person['name']}", "description": "This page does not exist.", "url": site["base_url"].rstrip("/") + "/", "image": preview_image, "theme": "#f4f5f7", "noindex": True}
    write(DIST / "404.html", env.get_template("404.html").render(page=not_found, **shared))

    for href, html in sizes:
        raw = html.encode("utf-8")
        print(f"  {href:<14} {len(raw) / 1024:5.1f} KB, {len(gzip.compress(raw, 9)) / 1024:4.1f} KB compressed")
    print("\nAddresses")
    for p in profiles:
        print(f"  {p['id']:<10} page  {p['url']}")
        print(f"  {'':<10} NFC   {p['nfc_url']}")
        print(f"  {'':<10} QR    dist/qr/{p['id']}.png  ({p['qr_url']})")

    if report.todos:
        print(f"\n{len(report.todos)} placeholder(s) still to fill in:")
        for where in report.todos:
            print(f"  TODO  {where}")
    if report.notes:
        print("\nNotes:")
        for message in report.notes:
            print(f"  note  {message}")
    if report.problems:
        print(f"\n{len(report.problems)} problem(s):")
        for message in report.problems:
            print(f"  !!    {message}")

    if report.problems or (args.strict and report.todos):
        print("\nBuild failed." if args.strict else "\nBuilt for preview, but fix the problems above before publishing.")
        return 1 if (args.strict or report.problems) else 0
    print("\nBuilt dist/" + ("" if not report.todos else " for preview. The deploy will refuse to publish until the placeholders are filled in."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
