#!/usr/bin/env python3
"""Add new photographs to the site.

Drop exported photos into add-photos/<Country>/ or add-photos/<Country>/<City>/,
then run this (or double-click "Add photos.command"). For each new photo it:

  * crops plain white or grey borders (Instagram-style frames)
  * makes two web copies, photos/<id>.jpg (2048 px) and photos/s/<id>.jpg (900 px), keeping
    the HDR of Lightroom HDR exports (see hdrjpeg.py) and leaving out GPS and other metadata
  * reads the camera settings (camera, lens, focal length, aperture, shutter, ISO, date)
  * adds an entry to the top of photos.json
  * moves your original into add-photos/added/ so it is not processed twice

The file name becomes the title, and #words become tags:
  add-photos/Sri Lanka/Kandy/Temple of the Tooth #architecture.jpg

It also removes entries whose web copy you deleted from photos/.
With --push it then commits the site files and pushes them to GitHub.
With --rebuild-from <folder> it remakes every web copy from the originals in that folder
(matched by file name and checked by content), for example after changing sizes.
"""
import argparse, hashlib, json, re, shutil, subprocess, sys
from pathlib import Path

try:
    from PIL import Image, ImageChops, ImageOps
except ImportError:
    sys.exit("Pillow is missing. Install it once with:\n  python3 -m pip install pillow")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hdrjpeg  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
INBOX = ROOT / "add-photos"
DONE = INBOX / "added"
BIG, SMALL = ROOT / "photos", ROOT / "photos" / "s"
MANIFEST, PLACES = ROOT / "photos.json", ROOT / "places.json"
SITEMAP = ROOT / "sitemap.xml"
SITE_URL = "https://minmuthuwickramarathne.github.io/photography/"  # change this (and the links in the head of index.html) if the site moves
BIG_PX, SMALL_PX = 2048, 900
IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp"}

COUNTRY_ALIASES = {"uk": "United Kingdom", "england": "United Kingdom", "great britain": "United Kingdom",
                   "britain": "United Kingdom", "scotland": "United Kingdom", "wales": "United Kingdom",
                   "sl": "Sri Lanka", "lk": "Sri Lanka", "srilanka": "Sri Lanka"}
TAG_ALIASES = {"train": "Rail", "trains": "Rail", "rail": "Rail", "railway": "Rail", "tram": "Rail", "trams": "Rail",
               "building": "Architecture", "buildings": "Architecture", "architecture": "Architecture",
               "city": "City", "skyline": "City", "cityscape": "City", "street": "Street",
               "nature": "Nature", "landscape": "Nature", "trees": "Nature", "forest": "Nature"}
CAMERA_NAME = re.compile(r"^(img|dsc|dscf|dscn|pxl|gopr|dji|_mg|mvimg|photo)[ _-]?\d", re.I)
UUID_NAME = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-", re.I)
CAMERA_MODELS = {"ILCE-6700": "Sony α6700"}


def sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower().replace("'", "").replace("’", "")).strip("-") or "photo"


def parse_name(stem):
    """'Night train #rail #city copy' -> ('Night train', ['Rail', 'City'], looks_like_camera_name)."""
    tags = [TAG_ALIASES.get(t.lower(), t[:1].upper() + t[1:]) for t in re.findall(r"#([\w-]+)", stem)]
    title = re.sub(r"#[\w-]+", "", stem)
    title = re.sub(r"\b(copy|edit|edited|final)\b|\(\d+\)", "", title, flags=re.I)
    title = re.sub(r"[_\s]+", " ", title).strip(" -_")
    camera_like = bool(CAMERA_NAME.match(title) or UUID_NAME.match(title)) or not title
    if title and not camera_like:
        title = title[0].upper() + title[1:]
    return title, list(dict.fromkeys(tags)), camera_like


def border_box(im):
    """Box that crops a plain border (all four corners the same colour), such as an Instagram frame, or None."""
    small = im.copy()
    small.thumbnail((900, 900))
    w, h = small.size
    px = small.load()
    corners = [px[1, 1], px[w - 2, 1], px[1, h - 2], px[w - 2, h - 2]]
    if max(abs(a[i] - b[i]) for a in corners for b in corners for i in range(3)) > 12:
        return None
    bg = Image.new("RGB", small.size, tuple(sum(c[i] for c in corners) // 4 for i in range(3)))
    r, g, b = ImageChops.difference(small, bg).split()
    mask = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v > 10 else 0)
    rows = [v / 255 for v in mask.resize((1, h), Image.BOX).tobytes()]
    cols = [v / 255 for v in mask.resize((w, 1), Image.BOX).tobytes()]

    def edge(values):  # a row/column is border when at least 82% of it is border colour
        k = 0
        while k < len(values) and values[k] <= 0.18:
            k += 1
        return k

    t, btm, l, rt = edge(rows), edge(rows[::-1]), edge(cols), edge(cols[::-1])
    if t + btm + l + rt == 0 or (t + btm) > h * 0.85 or (l + rt) > w * 0.85:
        return None
    sx, sy, pad = im.width / w, im.height / h, 2
    return (int((l + pad) * sx), int((t + pad) * sy), int((w - rt - pad) * sx), int((h - btm - pad) * sy))


def make_copies(src, pid):
    """Write photos/<pid>.jpg and photos/s/<pid>.jpg. Returns (has_hdr, (width, height) of the large copy)."""
    return hdrjpeg.web_copies(src, [(BIG / f"{pid}.jpg", BIG_PX), (SMALL / f"{pid}.jpg", SMALL_PX)], crop=border_box)


def exif_fields(im):
    ex = im.getexif()
    sub = ex.get_ifd(0x8769)
    out = {}
    num = lambda v: float(v) if v is not None else None
    model = ex.get(272)
    if model:
        out["camera"] = CAMERA_MODELS.get(model.strip(), model.strip())
    if sub.get(0xA434):
        out["lens"] = str(sub[0xA434]).strip()
    fl, fn, et = num(sub.get(0x920A)), num(sub.get(0x829D)), num(sub.get(0x829A))
    if fl:
        out["focal"] = round(fl)
    if fn:
        out["aperture"] = round(fn, 1)
    if et:
        out["shutter"] = f"1/{round(1 / et)}" if et < 1 else f"{et:g}"
    if sub.get(0x8827):
        iso = sub[0x8827]
        out["iso"] = iso[0] if isinstance(iso, tuple) else int(iso)
    date = sub.get(0x9003) or ex.get(306)
    if date and re.match(r"\d{4}:\d\d:\d\d", str(date)):
        out["taken"] = str(date)[:10].replace(":", "-")
    return out


def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def main():
    ap = argparse.ArgumentParser(description="Add photos from add-photos/ to the site.")
    ap.add_argument("--push", action="store_true", help="commit the site files and push to GitHub afterwards")
    ap.add_argument("--dry-run", action="store_true", help="show what would happen without changing anything")
    ap.add_argument("--rebuild-from", metavar="FOLDER", help="remake all web copies from the originals in FOLDER")
    args = ap.parse_args()
    if args.rebuild_from:
        return rebuild(Path(args.rebuild_from).expanduser(), args.push)

    photos = load_json(MANIFEST, [])
    # entries whose web copy was deleted from photos/ come off the site first,
    # so their originals can be added again in the same run
    removed = [p for p in photos if not (BIG / f"{p['id']}.jpg").exists()]
    photos = [p for p in photos if p not in removed]
    for p in removed:
        print(f"{'Would remove' if args.dry_run else 'Removed'} \"{p['title']}\" (its file was deleted from photos/)")
        if not args.dry_run:
            (SMALL / f"{p['id']}.jpg").unlink(missing_ok=True)
    places = {k: v for k, v in load_json(PLACES, {}).items() if isinstance(v, list)}
    place_names = {k.lower(): k for k in places}
    known = {p.get("hash"): p for p in photos if p.get("hash")}
    ids = {p["id"] for p in photos}
    BIG.mkdir(exist_ok=True)
    SMALL.mkdir(exist_ok=True)

    files = sorted(f for f in INBOX.rglob("*")
                   if f.is_file() and f.suffix.lower() in IMAGE_TYPES and DONE not in f.parents)
    skipped_heic = [f for f in INBOX.rglob("*") if f.suffix.lower() in {".heic", ".heif"} and DONE not in f.parents]
    added, notes, planned = [], [], 0

    for f in files:
        rel = f.relative_to(INBOX)
        folders = list(rel.parts[:-1])
        country = folders[0] if folders else ""
        key = country.lower()
        country = COUNTRY_ALIASES.get(key, COUNTRY_ALIASES.get(key.replace(" ", ""), country))
        place = folders[1] if len(folders) > 1 else ""
        place = place_names.get(place.lower(), place)
        title, tags, camera_like = parse_name(f.stem)

        digest = sha1(f)
        if digest in known:
            notes.append(f"Already on the site as \"{known[digest]['title']}\": {rel}")
            if not args.dry_run:
                move_done(f, rel)
            continue
        if camera_like:
            title = place or country or "Untitled"
            notes.append(f"No title in the file name {rel.name}: called it \"{title}\". Rename it next time, or edit photos.json.")
        if not country:
            notes.append(f"{rel.name} is not in a country folder, so it has no country.")
        if place and place not in places:
            notes.append(f"\"{place}\" is not in places.json yet, so it won't show on the globe. Add its coordinates there.")

        pid = base = slug(title)
        n = 2
        while pid in ids:
            pid = f"{base}-{n}"
            n += 1

        print(f"Adding  {rel}  ->  \"{title}\"", flush=True)
        if args.dry_run:
            ids.add(pid)
            planned += 1
            continue
        with Image.open(f) as src:
            meta = exif_fields(src)
        hdr, (width, height) = make_copies(f, pid)

        entry = {"id": pid, "title": title}
        if place:
            entry["place"] = place
        if country:
            entry["country"] = country
        entry.update({"tags": tags, "width": width, "height": height})
        if hdr:
            entry["hdr"] = True
        entry.update(meta)
        entry.update({"original": f.name, "hash": digest})
        added.append(entry)
        ids.add(pid)
        known[digest] = entry
        move_done(f, rel)

    newest_first = sorted(added, key=lambda p: p.get("taken", ""), reverse=True)
    photos = newest_first + photos
    if not args.dry_run and (added or removed):
        MANIFEST.write_text(json.dumps(photos, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    for f in skipped_heic:
        notes.append(f"Skipped {f.name}: HEIC isn't supported. Export it as JPEG.")
    for note in notes:
        print("Note:", note)
    if args.dry_run:
        print(f"\nDry run: would add {planned} and remove {len(removed)}. Nothing was changed.")
    else:
        print(f"\n{len(added)} added, {len(removed)} removed, {len(photos)} photos on the site.")

    if args.push and not args.dry_run:
        publish(added, removed)


def rebuild(folder, push):
    photos = load_json(MANIFEST, [])
    found = {}
    for root in (folder, DONE):
        for f in root.rglob("*") if root.exists() else []:
            if f.is_file() and f.suffix.lower() in IMAGE_TYPES:
                found.setdefault(f.name, []).append(f)
    missing = []
    for n, p in enumerate(photos, 1):
        src = next((f for f in found.get(p.get("original", ""), []) if not p.get("hash") or sha1(f) == p["hash"]), None)
        if not src:
            missing.append(p["title"])
            continue
        print(f"[{n}/{len(photos)}] {p['title']}", flush=True)
        hdr, (p["width"], p["height"]) = make_copies(src, p["id"])
        p.pop("hdr", None)
        if hdr:
            p["hdr"] = True
        for old in (BIG / f"{p['id']}.webp", SMALL / f"{p['id']}.webp"):
            old.unlink(missing_ok=True)
    MANIFEST.write_text(json.dumps(photos, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nRebuilt {len(photos) - len(missing)} photos." + (f" Originals not found for: {', '.join(missing)}" if missing else ""))
    if push:
        publish([], [])


def move_done(f, rel):
    target = DONE / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    n = 2
    while target.exists():
        target = target.with_name(f"{f.stem} ({n}){f.suffix}")
        n += 1
    shutil.move(str(f), str(target))


def write_sitemap():
    """List the page and every photo in sitemap.xml, so Google can find the pictures."""
    images = "".join(f"    <image:image><image:loc>{SITE_URL}photos/{p['id']}.jpg</image:loc></image:image>\n"
                     for p in load_json(MANIFEST, []))
    SITEMAP.write_text('<?xml version="1.0" encoding="UTF-8"?>\n'
                       '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
                       'xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">\n'
                       f"  <url>\n    <loc>{SITE_URL}</loc>\n{images}  </url>\n</urlset>\n", encoding="utf-8")


def publish(added, removed):
    if git("rev-parse", "--is-inside-work-tree").returncode:
        print("This folder is not a Git repository yet, so nothing was published.")
        return
    write_sitemap()
    git("add", "-A", "--", "index.html", "photos.json", "places.json", "sitemap.xml", "photos", "favicon.svg", "README.md")
    if not git("diff", "--cached", "--quiet").returncode:
        print("Nothing new to publish.")
        return
    if added:
        names = ", ".join(p["title"] for p in added[:3]) + (" and more" if len(added) > 3 else "")
        msg = f"Add {len(added)} photo{'s' if len(added) != 1 else ''}: {names}"
    elif removed:
        msg = f"Remove {len(removed)} photo{'s' if len(removed) != 1 else ''}"
    else:
        msg = "Update photos"
    c = git("commit", "-m", msg)
    if c.returncode:
        print(c.stdout + c.stderr)
        return
    print(f"Committed: {msg}")
    if not git("remote").stdout.strip():
        print("No GitHub remote is set up yet, so the commit stays on this computer. See README.md.")
        return
    p = git("push")
    print(p.stdout + p.stderr if p.returncode else "Pushed to GitHub. The site updates in a minute or two.")


if __name__ == "__main__":
    main()
