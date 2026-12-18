"""Colour management for export: sRGB (or another RGB profile) and CMYK via ICC profiles.

CMYK needs a real profile to look right. We do not bundle one (the free ones are AGPL); instead we discover
the profiles the OS ships (macOS ColorSync, Windows colour dir, Linux /usr/share/color/icc) and let the user pick
a print-lab profile. If none can be found we fall back to Pillow's basic, *uncalibrated* RGB->CMYK conversion."""
from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageCms

BASIC = "basic"
_PREFERRED = ["coated", "swop", "fogra", "generic cmyk", "default_cmyk", "japan", "gracol"]


def _dirs() -> list[Path]:
    if sys.platform == "darwin":
        return [Path("/Library/ColorSync/Profiles"), Path("/System/Library/ColorSync/Profiles"), Path.home() / "Library/ColorSync/Profiles"]
    if sys.platform == "win32":
        root = Path(os.environ.get("WINDIR", r"C:\Windows"))
        return [root / "System32" / "spool" / "drivers" / "color"]
    return [Path("/usr/share/color/icc"), Path("/usr/local/share/color/icc"), Path.home() / ".color/icc", Path.home() / ".local/share/color/icc"]


@lru_cache(maxsize=1)
def discover_profiles() -> list[dict]:
    found = []
    for d in _dirs() + [Path(p) for p in os.environ.get("ALB_ICC_DIRS", "").split(os.pathsep) if p]:
        if not d.exists():
            continue
        for f in d.rglob("*"):
            if f.suffix.lower() not in (".icc", ".icm") or not f.is_file():
                continue
            try:
                prof = ImageCms.getOpenProfile(str(f))
                space = prof.profile.xcolor_space.strip().upper()
                if space not in ("CMYK", "RGB"):
                    continue
                if prof.profile.device_class not in ("prtr", "mntr", "scnr", "spac"):
                    continue
                name = ImageCms.getProfileDescription(prof).strip() or f.stem
            except Exception:
                continue
            found.append({"path": str(f), "name": name, "space": space})
    found.sort(key=lambda p: (p["space"], p["name"].lower()))
    return found


def default_cmyk_profile() -> str | None:
    cmyk = [p for p in discover_profiles() if p["space"] == "CMYK"]
    for key in _PREFERRED:
        for p in cmyk:
            if key in p["name"].lower() or key in Path(p["path"]).stem.lower():
                return p["path"]
    return cmyk[0]["path"] if cmyk else None


def srgb_bytes() -> bytes:
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def resolve(opts: dict) -> dict:
    """Normalise the colour-related export options. Returns {mode, path, basic, embed}."""
    mode = str(opts.get("color_mode") or "srgb").lower()
    legacy = str(opts.get("icc") or "").lower()
    path = opts.get("icc_path") or (opts.get("icc") if legacy not in ("", "srgb", "none") else None)
    if mode == "cmyk":
        if path == BASIC:
            return {"mode": "cmyk", "path": None, "basic": True, "embed": False}
        path = path or default_cmyk_profile()
        return {"mode": "cmyk", "path": path, "basic": path is None, "embed": path is not None}
    return {"mode": "srgb", "path": path, "basic": False, "embed": legacy != "none" and path != "none"}


def convert(img: Image.Image, opts: dict, intent: str = "relative") -> tuple[Image.Image, bytes | None, dict]:
    """sRGB working image -> export colour space. Returns (image, icc_bytes_to_embed, info)."""
    c = resolve(opts)
    info = {"color_mode": c["mode"], "profile": None, "basic": c["basic"]}
    src = ImageCms.createProfile("sRGB")
    flags = ImageCms.Flags.BLACKPOINTCOMPENSATION
    it = ImageCms.Intent.RELATIVE_COLORIMETRIC if intent == "relative" else ImageCms.Intent.PERCEPTUAL
    if c["mode"] == "cmyk":
        if c["basic"]:
            return img.convert("CMYK"), None, info
        dst = ImageCms.getOpenProfile(c["path"])
        if dst.profile.xcolor_space.strip().upper() != "CMYK":
            raise ValueError(f"{Path(c['path']).name} is not a CMYK profile")
        out = ImageCms.profileToProfile(img, src, dst, renderingIntent=it, outputMode="CMYK", flags=flags)
        info["profile"] = ImageCms.getProfileDescription(dst).strip()
        return out, Path(c["path"]).read_bytes(), info
    if c["path"] and c["path"] != "none":
        dst = ImageCms.getOpenProfile(c["path"])
        if dst.profile.xcolor_space.strip().upper() != "RGB":
            raise ValueError(f"{Path(c['path']).name} is not an RGB profile")
        out = ImageCms.profileToProfile(img, src, dst, renderingIntent=it, outputMode="RGB", flags=flags)
        info["profile"] = ImageCms.getProfileDescription(dst).strip()
        return out, Path(c["path"]).read_bytes(), info
    info["profile"] = "sRGB"
    return img, (srgb_bytes() if c["embed"] else None), info


def soft_proof(img: Image.Image, opts: dict) -> Image.Image:
    """What the print will roughly look like on screen (only meaningful for CMYK)."""
    c = resolve(opts)
    if c["mode"] != "cmyk":
        return img
    if c["basic"]:
        return img.convert("CMYK").convert("RGB")
    srgb = ImageCms.createProfile("sRGB")
    cmyk = ImageCms.getOpenProfile(c["path"])
    t = ImageCms.buildProofTransform(srgb, srgb, cmyk, "RGB", "RGB",
                                     renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
                                     proofRenderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
                                     flags=ImageCms.Flags.SOFTPROOFING | ImageCms.Flags.BLACKPOINTCOMPENSATION)
    return ImageCms.applyTransform(img, t)
