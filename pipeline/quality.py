"""Data-quality rules (T56).

`check(record, seen_hashes)` returns {"passed": bool, "checks": {name: {"ok", "value", "limit"}}}.
Rules are cheap and run at collection time; heavier per-pixel checks for HS/MS cubes are in
`check_cube` and run during preprocessing.
"""
from __future__ import annotations

import io
import re
from datetime import datetime, timedelta, timezone

import numpy as np

from pipeline.records import Record

LIMITS = {
    "max_cloud_cover": 60.0,          # percent (MS/HS scene metadata)
    "max_future_skew_h": 1.0,         # captured_at may not be later than now + 1h
    "min_year": 2015,                 # Sentinel-2A launch
    "min_text_chars": 40,
    "min_english_ratio": 0.6,         # share of letters that are ASCII a-z
    "min_brightness": 20.0,           # mean luminance 0-255
    "max_brightness": 245.0,
    "min_sharpness": 15.0,            # variance of Laplacian
    "max_bad_band_fraction": 0.2,     # HS/MS cubes: bands that are all-NaN or constant
    "max_nan_fraction": 0.1,
}


def _c(ok: bool, value, limit) -> dict:
    return {"ok": bool(ok), "value": value, "limit": limit}


def _timestamp(rec: Record, now: datetime) -> dict:
    t = rec.captured_at
    ok = t.year >= LIMITS["min_year"] and t <= now + timedelta(hours=LIMITS["max_future_skew_h"])
    return _c(ok, t.isoformat(), f">= {LIMITS['min_year']} and <= now+{LIMITS['max_future_skew_h']}h")


def image_stats(data: bytes) -> tuple[float, float]:
    from PIL import Image

    g = np.asarray(Image.open(io.BytesIO(data)).convert("L"), dtype=np.float32)
    lap = g[1:-1, 1:-1] * -4 + g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:]
    return float(g.mean()), float(lap.var())


def check(rec: Record, seen_hashes: set[str] | None = None, image_bytes: bytes | None = None,
          now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    checks: dict[str, dict] = {"timestamp": _timestamp(rec, now)}
    if seen_hashes is not None and rec.sha256:
        checks["unique"] = _c(rec.sha256 not in seen_hashes, rec.sha256[:12], "not seen before")

    if rec.modality in ("MS", "HS"):
        cc = rec.meta.get("cloud_cover")
        if cc is not None:
            checks["cloud_cover"] = _c(cc <= LIMITS["max_cloud_cover"], cc, LIMITS["max_cloud_cover"])

    elif rec.modality in ("RGB", "VID") and image_bytes is not None:
        try:
            bright, sharp = image_stats(image_bytes)
            checks["brightness"] = _c(LIMITS["min_brightness"] <= bright <= LIMITS["max_brightness"], round(bright, 1),
                                      f"{LIMITS['min_brightness']}-{LIMITS['max_brightness']}")
            checks["sharpness"] = _c(sharp >= LIMITS["min_sharpness"], round(sharp, 1), LIMITS["min_sharpness"])
        except Exception as e:  # noqa: BLE001 - undecodable image is a quality failure
            checks["decodable"] = _c(False, type(e).__name__, "valid image")

    elif rec.modality == "TXT":
        text = rec.meta.get("text", "")
        letters = re.findall(r"[^\W\d_]", text)
        ratio = (sum(c.isascii() for c in letters) / len(letters)) if letters else 0.0
        checks["length"] = _c(len(text) >= LIMITS["min_text_chars"], len(text), LIMITS["min_text_chars"])
        checks["language"] = _c(ratio >= LIMITS["min_english_ratio"], round(ratio, 2), LIMITS["min_english_ratio"])

    return {"passed": all(c["ok"] for c in checks.values()), "checks": checks}


def check_cube(cube: np.ndarray) -> dict:
    """HS/MS cube (bands, H, W): NaN fraction and dead/constant band fraction."""
    nan_frac = float(np.isnan(cube).mean())
    bad = 0
    for b in cube:
        v = b[~np.isnan(b)]
        if v.size == 0 or float(v.std()) == 0.0:
            bad += 1
    bad_frac = bad / cube.shape[0]
    checks = {
        "nan_fraction": _c(nan_frac <= LIMITS["max_nan_fraction"], round(nan_frac, 4), LIMITS["max_nan_fraction"]),
        "bad_band_fraction": _c(bad_frac <= LIMITS["max_bad_band_fraction"], round(bad_frac, 4), LIMITS["max_bad_band_fraction"]),
    }
    return {"passed": all(c["ok"] for c in checks.values()), "checks": checks}
