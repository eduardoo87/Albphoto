"""Print-ready rendering and export: exact DPI / pixel size, bleed, margins, crop marks, ICC, JPEG/PNG/TIFF/PDF."""
from __future__ import annotations

import io
import os
import re
import tempfile
from pathlib import Path

from PIL import Image, ImageCms, ImageDraw, ImageFont, ImageOps

from . import metadata  # noqa: F401  (registers HEIF opener)
from .sizes import IN, mm_to_px

MARK_SLUG_MM = 8.0


def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def srgb_profile_bytes() -> bytes:
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def resolve_output(page: dict, opts: dict) -> dict:
    """Work out pixel size / dpi for one page under the export options (no rendering)."""
    bleed = page.get("bleed_mm", 0.0) if opts.get("include_bleed", True) else 0.0
    pad = bleed + (MARK_SLUG_MM if opts.get("crop_marks") else 0.0)
    w_mm = page["width_mm"] + 2 * pad
    h_mm = page["height_mm"] + 2 * pad
    dpi = float(page.get("overrides", {}).get("dpi") or opts.get("dpi", 300))
    if opts.get("mode") == "pixels" and not page.get("overrides", {}).get("dpi"):
        long_px = float(opts.get("long_edge_px", 3000))
        dpi = long_px / (max(w_mm, h_mm) / IN)
    return {"dpi": round(dpi, 2), "w_px": mm_to_px(w_mm, dpi), "h_px": mm_to_px(h_mm, dpi),
            "w_mm": round(w_mm, 2), "h_mm": round(h_mm, 2), "pad_mm": pad, "bleed_mm": bleed}


_img_cache: dict[str, Image.Image] = {}


def load_full(path: str) -> Image.Image:
    im = _img_cache.get(path)
    if im is None:
        im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
        if len(_img_cache) > 6:
            _img_cache.pop(next(iter(_img_cache)))
        _img_cache[path] = im
    return im


def _rounded_mask(size: tuple[int, int], radius_px: float) -> Image.Image:
    k = 3
    m = Image.new("L", (size[0] * k, size[1] * k), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, size[0] * k - 1, size[1] * k - 1), radius=radius_px * k, fill=255)
    return m.resize(size, Image.LANCZOS)


def render_page(page: dict, photos_by_id: dict[str, dict], opts: dict | None = None, preview_px: int | None = None) -> Image.Image:
    opts = opts or {}
    out = resolve_output(page, opts)
    dpi = out["dpi"]
    if preview_px:                      # fast on-screen preview: long edge = preview_px
        dpi = preview_px / (max(out["w_mm"], out["h_mm"]) / IN)
        out["w_px"], out["h_px"] = mm_to_px(out["w_mm"], dpi), mm_to_px(out["h_mm"], dpi)
    s = dpi / IN
    pad_px = out["pad_mm"] * s
    canvas = Image.new("RGB", (out["w_px"], out["h_px"]), (255, 255, 255))
    d = ImageDraw.Draw(canvas)
    bleed = out["bleed_mm"]
    bg = _hex(page.get("bg", "#ffffff"))
    d.rectangle((round(pad_px - bleed * s), round(pad_px - bleed * s),
                 round(pad_px + (page["width_mm"] + bleed) * s) - 1, round(pad_px + (page["height_mm"] + bleed) * s) - 1), fill=bg)

    for cell in page.get("cells", []):
        photo = photos_by_id[cell["photo_id"]]
        X0, Y0 = round(pad_px + cell["x"] * s), round(pad_px + cell["y"] * s)
        X1, Y1 = round(pad_px + (cell["x"] + cell["w"]) * s), round(pad_px + (cell["y"] + cell["h"]) * s)
        cw_px, ch_px = max(1, X1 - X0), max(1, Y1 - Y0)
        border = cell.get("border_mm", page.get("border_mm", 0.0)) or 0.0
        bpx = round(border * s)
        src = load_full(photo["path"])
        tile = Image.new("RGB", (cw_px, ch_px), _hex(cell.get("border_color", page.get("border_color", "#ffffff"))) if bpx else bg)
        iw, ih = cw_px - 2 * bpx, ch_px - 2 * bpx
        if iw > 0 and ih > 0:
            if cell.get("fit") == "contain":
                k = min(iw / src.width, ih / src.height)
                nw, nh = max(1, round(src.width * k)), max(1, round(src.height * k))
                scaled = src.resize((nw, nh), Image.LANCZOS)
                tile.paste(scaled, (bpx + (iw - nw) // 2, bpx + (ih - nh) // 2))
            else:
                c = cell["crop"]
                box = (c["x"] * src.width, c["y"] * src.height, (c["x"] + c["w"]) * src.width, (c["y"] + c["h"]) * src.height)
                tile.paste(src.resize((iw, ih), Image.LANCZOS, box=box, reducing_gap=3.0), (bpx, bpx))
        radius = cell.get("radius_mm", page.get("radius_mm", 0.0)) or 0.0
        if radius > 0:
            canvas.paste(tile, (X0, Y0), _rounded_mask((cw_px, ch_px), radius * s))
        else:
            canvas.paste(tile, (X0, Y0))

    cap = (page.get("caption") or "").strip()
    if cap:
        size_px = max(8, round(3.2 * s))
        try:
            font = ImageFont.load_default(size=size_px)
        except TypeError:  # very old Pillow
            font = ImageFont.load_default()
        tx = pad_px + page["width_mm"] * s / 2
        ty = pad_px + (page["height_mm"] - max(page["margin"]["b"], 6) / 2) * s
        lum = sum(bg) / 3
        d.text((tx, ty), cap, fill=(30, 30, 30) if lum > 128 else (235, 235, 235), font=font, anchor="mm")

    if opts.get("crop_marks"):
        k = IN and s
        L, off, wpx = 5.0 * k, (bleed + 1.0) * k, max(1, round(0.25 * k))
        x0, y0 = pad_px, pad_px
        x1, y1 = pad_px + page["width_mm"] * s, pad_px + page["height_mm"] * s
        for (cx, cy, sx, sy) in ((x0, y0, -1, -1), (x1, y0, 1, -1), (x0, y1, -1, 1), (x1, y1, 1, 1)):
            d.line((cx + sx * off, cy, cx + sx * (off + L), cy), fill=(0, 0, 0), width=wpx)
            d.line((cx, cy + sy * off, cx, cy + sy * (off + L)), fill=(0, 0, 0), width=wpx)
        for f in page.get("folds", []):     # fold ticks on the slug (top/bottom or left/right)
            if f["orient"] == "v":
                fx = pad_px + f["pos_mm"] * s
                d.line((fx, y0 - (off + L), fx, y0 - off), fill=(0, 0, 0), width=wpx)
                d.line((fx, y1 + off, fx, y1 + off + L), fill=(0, 0, 0), width=wpx)
    return canvas


def _convert_icc(img: Image.Image, icc_path: str | None) -> tuple[Image.Image, bytes | None]:
    if not icc_path or str(icc_path).lower() == "srgb":
        return img, srgb_profile_bytes()
    if str(icc_path).lower() == "none":
        return img, None
    src = ImageCms.createProfile("sRGB")
    dst = ImageCms.getOpenProfile(icc_path)
    space = dst.profile.xcolor_space.strip().upper()
    mode = "CMYK" if space == "CMYK" else "RGB"
    out = ImageCms.profileToProfile(img, src, dst, renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
                                    outputMode=mode, flags=ImageCms.Flags.BLACKPOINTCOMPENSATION)
    return out, open(icc_path, "rb").read()


def _safe(name: str) -> str:
    return re.sub(r"[^\w.\-]+", "_", name).strip("_") or "page"


def export_pages(pages: list[dict], photos_by_id: dict[str, dict], out_dir: str, opts: dict, progress=None) -> list[dict]:
    """Writes files into out_dir; returns one record per output file/page."""
    fmt = opts.get("format", "jpeg").lower()
    quality = int(opts.get("quality", 95))
    out_dir_p = Path(out_dir)
    out_dir_p.mkdir(parents=True, exist_ok=True)
    results = []
    pdf_tmp: list[str] = []
    tmpdir = tempfile.mkdtemp(prefix="albpdf_") if fmt == "pdf" else None
    for n, page in enumerate(pages, start=1):
        o = resolve_output(page, opts)
        img = render_page(page, photos_by_id, opts)
        popt = opts
        img, icc = _convert_icc(img, page.get("overrides", {}).get("icc") or opts.get("icc"))
        label = _safe(page.get("print_label") or page.get("size_id") or "page")
        stem = opts.get("name_pattern", "{n:03d}_{size}").format(n=n, size=label, title=_safe(page.get("title", "")))
        dpi = (round(o["dpi"]), round(o["dpi"]))
        if fmt == "pdf":
            path = os.path.join(tmpdir, f"{n:04d}.jpg")
            img.save(path, "JPEG", quality=quality, dpi=dpi, icc_profile=icc, subsampling=0)
            pdf_tmp.append(path)
        else:
            ext = {"jpeg": "jpg", "jpg": "jpg", "png": "png", "tiff": "tif", "tif": "tif"}[fmt]
            path = str(out_dir_p / f"{stem}.{ext}")
            kw = {"dpi": dpi}
            if icc:
                kw["icc_profile"] = icc
            if ext == "jpg":
                img.save(path, "JPEG", quality=quality, subsampling=0, optimize=True, **kw)
            elif ext == "png":
                img.save(path, "PNG", **kw)
            else:
                img.save(path, "TIFF", compression="tiff_lzw", **kw)
        results.append({"page_id": page["id"], "index": n, "file": None if fmt == "pdf" else path, "w_px": img.width,
                        "h_px": img.height, "dpi": o["dpi"], "w_mm": o["w_mm"], "h_mm": o["h_mm"]})
        if progress:
            progress(n, len(pages))
    if fmt == "pdf":
        import img2pdf

        pdf_path = str(out_dir_p / f"{opts.get('pdf_name', 'album')}.pdf")
        with open(pdf_path, "wb") as fh:
            fh.write(img2pdf.convert(pdf_tmp))
        for r in results:
            r["file"] = pdf_path
        for f in pdf_tmp:
            os.remove(f)
        os.rmdir(tmpdir)
    return results
