# Albphoto

A desktop app (macOS + Windows) that turns a pile of photos into print-ready albums.
**Electron + React** for the interface, a **local Python engine** for everything smart.
Nothing is uploaded: face detection, quality scoring and layout all run on your computer.

```
Electron (UI, dialogs)  ──HTTP 127.0.0.1 + token──▶  Python engine (FastAPI)
React canvas / inspector                              EXIF · faces · quality · timeline · layout · fold safety · export
```

## What it does

| Area | Details |
|---|---|
| **Import** | Files or whole folders (JPEG, PNG, TIFF, WebP, HEIC/HEIF, BMP). EXIF orientation is applied. Re-importing skips photos already in the project. |
| **Timeline** | Sorts by capture time (EXIF `DateTimeOriginal` + sub-seconds → filename like `IMG_20240615_150000` → file date). Photos are grouped into **events** where the gap is unusually large for *your* library (adaptive: `max(150 min, 6 × median shooting gap)`), at a long gap over midnight, or at a GPS jump (>25 km). Per-camera clock offsets fix unsynchronised cameras. |
| **Smart clean-up** | Near-duplicate / burst grouping (perceptual hash + time window) keeping the best shot; blur detection; closed eyes and smile scoring (MediaPipe); under/over-exposure; low-resolution warnings. |
| **Print sizes** | Catalogue of inch prints (3.5×5 … 20×24), metric prints (9×13 … 40×60 cm), **large format / wall art** (30×60, 30×90, 40×50, 50×70, 60×90, 70×100, 80×120, 100×150 cm …, 24×36", panoramas), paper (A6–A0, B2, B1, Letter, Legal, Tabloid), and photobook pages. *Single prints* mode picks the best size per photo (least cropping, enough dpi). |
| **Auto layout** | Collage pages, photobook **spreads**, or single prints. Layouts are searched exhaustively (≤5 photos) or by sampling, scored on cropping, faces, size balance (best shot gets to be the hero), tiny cells, resolution and folds. Reading order follows the timeline. |
| **Layout suggestions** | The **Layouts** tab shows 12+ genuinely different arrangements of the photos on the current page – grids, justified rows/columns, hero-photo layouts (left/right/top/bottom, filmstrip), mosaics, gallery mats and "uncropped" frames for a single photo, and for spreads *across the spread* vs *page by page*. Each is scored with the same face/fold/crop/resolution maths as auto-arrange and carries a print-safety badge; click to apply (Undo reverts), "Show more" for the next batch. |
| **Photographer profile** | Optional first-run profile: name, logo, website, email, Facebook, Instagram, telephone, language. Stored **only on this computer** (`profile.json` + `logo.png` in the app's config folder); skipping it changes nothing. Name and a tiny logo appear in the top bar. |
| **Album info sheet** | Optional one-page PDF written next to the exported prints for your print lab: creation date, album name, customer, print sizes and counts (with album page numbers), file list, resolution/colour/format, notes, and your logo and contact details. Every item can be ticked on/off per export. The PDF is written in the language chosen in the profile (English, Română, Deutsch, Français, Español, Italiano, Português, Nederlands); the app itself stays English. |
| **Face-safe folds & cuts** | Faces are detected per photo. Every page knows its **fold / gutter / cut lines** and **trim edge**. A face that a fold, cut line or trim cuts through is **critical**; a face within the safety band (default 8 mm of a fold, 3 mm of an edge) is a **warning**. The layout search avoids these, **Auto-fix** re-pans crops and swaps photos, and the UI shows overlays, per-page dots in the page strip, a project-wide count and a print-safety report in the Export tab. |
| **Per-print customisation** | Every page has its own size/orientation, margins (each side), gap, bleed, full-bleed, background, border, corner radius, caption, fold positions, min dpi and dpi override. Every photo can be panned, zoomed, set to fill/fit, have its own border/radius, or be crop-locked. Drag a photo handle to swap, drop library photos on a cell. Undo/redo. |
| **Export** | By **dpi** (150/200/300/400/600/custom) or by **exact pixels** (long edge). JPEG, TIFF (LZW), PNG (sRGB only), or one multi-page PDF at true physical size. Optional bleed, crop marks and fold ticks. **Colour: sRGB or CMYK** – CMYK uses an ICC profile (the OS's, e.g. SWOP, picked automatically, or your print lab's `.icc`), and Preview soft-proofs it. **File names** are numbered per print from the project name: `Summer in Lisbon_01.jpg`, `_02`, … (a partial export keeps each print's album number; optional size suffix; PDF is `<name>.pdf`). Shows the exact pixel size per page before you export. |
| **Long tasks** | Import and export show a live card: `48 / 90 photos · 14/s · about 3 sec left`, the files being processed, and a **Cancel** button (an import keeps what was already analysed; an export keeps the prints already written). Analysis results are cached on disk, so re-importing photos you have analysed before is instant. When a task that took 8 s or more finishes while Albphoto is in the background you get a system notification, a dock bounce (macOS) or taskbar flash (Windows), and the taskbar/dock icon shows the progress bar while it runs. |
| **Selector (Import folder)** | *Import folder* opens a selector instead of importing blindly. **Manual:** every photo of the folder full-screen – scroll the mouse wheel or use the arrow keys, press **ENTER** to select (a green mark shows `Selected #3 of 12`, the header shows the running count), **Finish** imports only the selected photos; *Select all* / *Import all* check everything. A Lightroom-style **timeline** (the folder split by day, green ticks where you have selected, a marker showing where you are, click/drag to jump) plus a **film strip** and the **file name, date/time, size and sub-folder** always visible. **Auto selection:** choose a style (**Wedding**, Party/event, Portraits of chosen people, Travel & scenery), tick options (include group photos, include detail shots such as rings/flowers/cake, prioritise the bride & groom, prefer smiles, skip blurry/eyes-closed, spread over the timeline) and a number (10 / 20 / 30 / 40 or custom). It analyses the whole folder (**this takes a while – the screen says so, shows a live estimate, can be cancelled and notifies you when done**), finds the recurring **people** with a local face-recognition model (the two most photographed are assumed to be the couple – tap faces to change), then picks the best frames: sharp, eyes open, one per burst, spread over the day, with quotas for the couple, groups and details. The optional **smart model** (CLIP image encoder, 89 MB, MIT licence; downloaded once from Hugging Face when you press the button, checksum-verified, then fully offline) lets it also tag kisses, first dance, ceremony, rings, cake, bouquet, décor, drop junk shots, add a small "looks good" score and guess which recurring face is the bride and which the groom from their clothes. **Shot list:** type or paste what you want – bullets, or a sentence such as *"bride preparations, close ups, portraits, groups and dancing pictures of the groom and bride"* – or tap ready-made chips. Each item becomes a row (typos like "fancing" are corrected, "of the groom and bride" applies to the whole sentence), rows can be weighted ×1–×5, and the picks are shared between them. Ready-made types use face geometry (close-ups, portraits, groups, couple together), who is in the photo (bride / groom / the ticked people) and the smart model's moment labels (preparations, ceremony, rings, dancing, kiss, cake…); anything else you type is matched by the smart model's *text half* (a further ~65 MB, same one-time download). Rows that find nothing say so and hand their share to the other rows. Changing options, people or the number re-picks instantly; *Review & adjust* opens the picks in the manual viewer before **Finish**. |
| **Projects** | The app opens on a **project list** (cover photo, pages, photos, last edited) with New, Open file, Rename, Duplicate and Delete (deleted projects go to a `.trash` folder, photos are never touched). Projects live in `~/Albphoto Projects` (a plain local folder – deliberately **not** Documents/Pictures, which Windows/macOS often sync to OneDrive/iCloud) as `.albphoto` JSON and **autosave** as you work. **⚙ Settings** on the project list lets you choose another folder (optionally moving existing projects, never overwriting) and warns if the folder is inside OneDrive, iCloud, Dropbox, Google Drive, etc. Projects from an earlier version in `Documents/Albphoto Projects` are still found until you pick a folder; the photo analysis is stored, so re-opening is instant. |

## Credits & licence

Created by **Eduard Stefan**. Albphoto is **free to use** (see [`LICENSE`](LICENSE)): free of charge for personal and
commercial work; selling the app itself or distributing modified versions needs the author's permission. The startup
splash and the About box show this; the wording lives in `electron/credits.cjs` and `electron/splash.html`.
(The licence text is a plain-language template – have a lawyer review it before you rely on it.)

## Run it (development)

Prereqs: Node 20+, Python 3.10+.

```bash
python3 -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r engine/requirements.txt
npm install
npm run dev            # starts Vite + Electron; Electron spawns the Python engine itself
```

Other useful commands:

```bash
npm run test:engine    # Python tests (engine + HTTP API)
npm run typecheck      # TypeScript
npm run engine         # run the engine alone on :8765
npm run dev:web        # UI in a normal browser at http://localhost:5173 (needs `npm run engine`;
                       # import/save/open then ask for typed paths instead of native dialogs)
```

On Linux you may need `libegl1` for MediaPipe (`apt install libegl1`). If MediaPipe cannot load, the engine
automatically falls back to a bundled OpenCV Haar cascade (faces only – no blink/smile scoring).

## Build installers

```bash
npm run dist           # builds the UI, bundles the engine with PyInstaller, runs electron-builder
```

PyInstaller and electron-builder don't cross-compile: run it on a Mac for `.dmg` and on Windows for the NSIS
installer. `.github/workflows/build.yml` does both on CI. **The installer pipeline is untested** – see *Status*. (A Linux PyInstaller build of the engine was tried: it starts, finds its bundled models and detects faces. It is ~700 MB unpacked because `--collect-all mediapipe` and OpenCV are bundled whole; trimming that is a known to-do.)

## Layout of the repo

```
electron/            main process (spawns engine, native dialogs) + preload bridge
src/                 React UI (App, PageView canvas, Library, Inspector, ArrangeDialog)
engine/albengine/    sizes · metadata · faces · analysis · timeline · layout · safety · arrange · render · server
engine/tests/        pytest suite
scripts/             engine bundling
```

## How the "face on the fold" logic works

1. `faces.py` returns normalised face boxes per photo (landmarks → box, padded for hair/chin).
2. `layout.py` enumerates guillotine layouts in reading order. For each candidate it maps every face into **page
   millimetres** through the cell's crop and adds a cost when that box touches a fold/cut/trim line
   (`safety.box_conflict`). The best candidates are polished with an exact crop-slide search per cell.
3. For spreads the engine also tries *fold-aligned* layouts (each page laid out separately) and, for a single photo
   with a face on the gutter, confines it to one page.
4. `safety.analyze_page` re-checks the final result and produces the issues the UI shows; `autofix_page`
   re-pans and swaps photos to clear what is left.

## Third-party models

`face_landmarker.task` (Google MediaPipe, Apache-2.0), `face_detection_yunet_2023mar.onnx` (YuNet, MIT) and
`face_recognition_sface_2021dec.onnx` (SFace, Apache-2.0; both from the OpenCV Zoo, used by the Selector's Auto mode to tell people apart) and `haarcascade_frontalface_default.xml` (OpenCV, BSD-style
Intel licence) are bundled in `engine/albengine/models/`, as are the DejaVu Sans fonts used for the album info PDF
(free licence, see `models/fonts/DejaVu-LICENSE.txt`); PDFs are written with ReportLab (BSD). The real-face tests use `engine/tests/face_sample.jpg`,
which is **not committed** (image licensing) – drop any portrait there to enable them; otherwise they are skipped.

## Status / honest limits

* Verified here: all engine logic (24 pytest tests incl. real-face detection, EXIF/orientation/filename fallbacks,
  duplicate grouping, timeline events, fold/trim/low-res detection, layout, exact export pixel sizes, PDF/TIFF/JPEG
  with ICC), the HTTP API, the React UI driven end-to-end in Chromium, and the Electron shell starting the engine
  under Linux/xvfb.
* **Not verified**: running on macOS or Windows, the PyInstaller/electron-builder installers (code signing and
  notarisation are not set up), HEIC files (decoder is wired in but not exercised), and CMYK ICC conversion
  (tested here with Ghostscript's SWOP profile for JPEG, TIFF and PDF; not tested with a real lab profile, and not on macOS/Windows where the profile discovery looks in the system ColorSync / colour folders).
* CMYK needs a profile to be accurate. None is bundled (the only freely available ones are AGPL); the app uses the system's, or one you choose, or – with a warning – a basic uncalibrated conversion.
* Faces are detected with MediaPipe, which is much better than Haar but still misses tiny or heavily rotated faces.
  Faces smaller than ~0.15 % of the image area are ignored for fold decisions.
* Auto selection without the smart model is rules + face identity only. With it, moment labels come from *zero-shot* CLIP matching, which is **experimental**: I could only test it on generic photos here (no wedding photos), where it was deliberately made conservative (a label needs a high score and must beat the generic "people" label; look-alikes such as watches/hands are decoys). Expect some misses and the odd wrong tag; the bride/groom guess is based on clothes and can be wrong – the faces are always shown so you can correct it. Free-text shot-list lines are even less predictable than the ready-made types (they rank photos by similarity to your words, so you always get *something* – check the preview). A larger CLIP model would be more accurate but slower. Faces under ~36 px on the 720 px working copy are ignored for identity. Verified here with real photos on Linux (people found, picks, timeline, keyboard/wheel, cancel); the speed (~9 photos/s on 4 cores for 24 MP JPEGs) will differ on your machine.
* Not built yet: RAW files, text/decorative embellishments beyond a caption, rotating individual photos, gang-printing
  several prints on one paper sheet with cut guides, place names from GPS, and batch upload to print labs.
