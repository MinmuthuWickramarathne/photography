# Minmuthu Wickramarathne photography

Railways, tram lines, old stone and big skies from Sri Lanka and the United Kingdom.

Live site: https://minmuthuwickramarathne.github.io/photography/

## Add photos (no code)

1. Export the photo from Lightroom (any size; JPEG, PNG or TIFF).
2. Drop it into `add-photos/Sri Lanka/` or `add-photos/United Kingdom/`. For the globe, put it in a city folder inside, such as `add-photos/Sri Lanka/Kandy/`.
3. Name the file after its title: `Temple of the Tooth.jpg`. Add filter tags with `#`: `Night train at Fort #rail #city.jpg`.
4. Double-click **Add photos.command**. In VS Code you can use *Terminal → Run Task → Add photos and publish* instead.

For each photo, the tool:

- crops plain white or grey frames
- makes web copies (2048 px and 900 px JPEG, without GPS or other hidden file data), keeping the HDR of Lightroom HDR exports (see below)
- reads the camera settings for the lightbox
- puts the photo at the top of the site
- moves your original into `add-photos/added/`

It then commits and pushes, and GitHub Pages updates in a minute or two.
Your originals never go to GitHub: `add-photos/` is ignored by Git.

## HDR

Export from Lightroom with **HDR output** on (JPEG). Those files hold your normal picture plus a "gain map" that tells HDR screens how much brighter each area can go. The tool resizes both and keeps your exact HDR settings (`tools/hdrjpeg.py`). Chrome, Edge and Safari then show the full HDR on HDR screens (recent MacBooks, iPhones, many Android phones); other screens show the normal picture. Photos shown in HDR get an **HDR** badge in the lightbox.

If you change sizes or quality later, remake every copy from your originals with:

```bash
python3 tools/add_photos.py --rebuild-from ~/Desktop/PhotosForWebsite
```

## Change or remove photos

| To | Do this |
| --- | --- |
| Remove a photo | Delete its file from `photos/` (named after the title), then run **Add photos.command** |
| Fix a title, place or tags | Edit that photo's entry in `photos.json`, then run **Add photos.command** |
| Reorder | Move entries in `photos.json`: the first 48 also fill the 3D ring |
| Put a new city on the globe | Add `"City": [latitude, longitude]` to `places.json` |

## Preview on your computer

Double-click **Preview site.command**. It opens http://localhost:8000.
Opening `index.html` directly doesn't load the photos, because browsers block that for local files.

## Files

- `index.html`: the whole site: layout, styles and scripts (three.js from cdnjs for the 3D ring and globe; NASA Earth imagery is loaded from jsDelivr when visitors scroll near the globe)
- `photos.json`: every photo's title, place, tags and camera settings, in display order
- `places.json`: coordinates of places for the globe
- `photos/` and `photos/s/`: large and small web copies
- `tools/add_photos.py`: the add-photos tool (Python 3 + Pillow: `python3 -m pip install pillow`)
- `tools/hdrjpeg.py`: resizes photos while keeping their HDR gain map

## First-time GitHub setup

1. Create an empty public repository named `photography` on GitHub. Don't add a README.
2. In this folder, run:
   ```bash
   git remote add origin https://github.com/MinmuthuWickramarathne/photography.git
   git push -u origin main
   ```
3. On GitHub, go to *Settings → Pages*. Set *Source: Deploy from a branch*, *Branch: main / (root)*, then save.
