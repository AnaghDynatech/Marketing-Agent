"""Post-generation check hook. It only reports: a failed check is a warning for the reviewer, never an error and
never a retry (each regeneration is a person's decision, and a paid call).

Checks: size and aspect ratio; logo lockup present in its zone (template match with numpy, a heuristic); exact
text and no extra text need OCR. No OCR library is installed in this repo, so OCR is an interface (`OcrEngine`)
with a stub (`NoOcr`) that reports "not_checked". Plug a real engine in later without changing this module.
"""
from __future__ import annotations

import io
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

import numpy as np
from PIL import Image

ASPECT_TOLERANCE = 0.02
LOGO_MATCH_THRESHOLD = 0.55


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: str  # "pass" | "warn" | "not_checked"
    detail: str


class OcrEngine(Protocol):
    available: bool

    def read_lines(self, image: Image.Image) -> list[str]: ...


class NoOcr:
    available = False

    def read_lines(self, image: Image.Image) -> list[str]:
        return []


def _ratio(text: str) -> float:
    a, b = (float(x) for x in text.split(":"))
    return a / b


def check_size(image: Image.Image, build: dict) -> list[CheckResult]:
    w, h = image.size
    want_w, want_h = (int(x) for x in build["size"].split("x"))
    target = _ratio(build["aspect_ratio"])
    results = [CheckResult("aspect_ratio", "pass" if abs(w / h - target) / target <= ASPECT_TOLERANCE else "warn",
                           f"image {w}x{h} ({w / h:.3f}), layout {build['aspect_ratio']} ({target:.3f})")]
    results.append(CheckResult("size", "pass" if (w, h) == (want_w, want_h) else "warn",
                               f"image {w}x{h}, requested {want_w}x{want_h}"))
    return results


def _gray(image: Image.Image) -> np.ndarray:
    return np.asarray(image.convert("L"), dtype=np.float32)


def _best_match(region: np.ndarray, template: np.ndarray) -> float:
    th, tw = template.shape
    if region.shape[0] < th or region.shape[1] < tw:
        return 0.0
    windows = np.lib.stride_tricks.sliding_window_view(region, (th, tw))
    t = template - template.mean()
    t_norm = float(np.sqrt((t * t).sum())) or 1.0
    w = windows - windows.mean(axis=(2, 3), keepdims=True)
    w_norm = np.sqrt((w * w).sum(axis=(2, 3)))
    w_norm[w_norm == 0] = 1.0
    scores = (w * t).sum(axis=(2, 3)) / (w_norm * t_norm)
    return float(scores.max())


def check_logo(image: Image.Image, build: dict, logo_path: Path | None) -> CheckResult:
    if logo_path is None or not Path(logo_path).exists():
        return CheckResult("logo_present", "not_checked", "logo file not available to compare")
    zone = next((z["box"] for z in build["spec"]["zones"] if z["zone"] == "logo"), None)
    if zone is None:
        return CheckResult("logo_present", "not_checked", "layout has no logo zone")
    logo = Image.open(logo_path).convert("RGBA")
    flat = Image.new("RGB", logo.size, "white")
    flat.paste(logo, mask=logo.split()[3])
    w, h = image.size
    x0, y0, x1, y1 = zone
    region = image.crop((max(0, int(w * (x0 - 6) / 100)), max(0, int(h * (y0 - 4) / 100)),
                         min(w, int(w * (x1 + 6) / 100)), min(h, int(h * (y1 + 4) / 100))))
    expected = w * (x1 - x0) / 100
    scale = 96 / expected  # work at ~96 px logo width: fast, and enough for a presence check
    small = region.resize((max(1, int(region.width * scale)), max(1, int(region.height * scale))))
    best = 0.0
    for factor in (0.7, 0.85, 1.0, 1.15):
        tw = max(8, int(96 * factor))
        th = max(4, int(tw * flat.height / flat.width))
        best = max(best, _best_match(_gray(small), _gray(flat.resize((tw, th)))))
    status = "pass" if best >= LOGO_MATCH_THRESHOLD else "warn"
    return CheckResult("logo_present", status, f"best match {best:.2f} in the logo zone (threshold {LOGO_MATCH_THRESHOLD})")


def check_text(image: Image.Image, build: dict, ocr: OcrEngine) -> list[CheckResult]:
    if not getattr(ocr, "available", False):
        note = "no OCR engine in this repo; the reviewer checks the text by eye"
        return [CheckResult("exact_text", "not_checked", note), CheckResult("no_extra_text", "not_checked", note)]
    seen = [" ".join(x.split()).lower() for x in ocr.read_lines(image)]
    expected = [" ".join(it["text"].split()).lower() for it in build["spec"]["text_items"]]
    blob = " ".join(seen)
    missing = [t for t in expected if t not in blob]
    extra = [s for s in seen if s and not any(s in t for t in expected)]
    return [
        CheckResult("exact_text", "warn" if missing else "pass", f"missing or changed: {missing}" if missing else "all text found"),
        CheckResult("no_extra_text", "warn" if extra else "pass", f"unexpected text: {extra}" if extra else "no extra text"),
    ]


def run_checks(image_bytes: bytes, build: dict, logo_path: Path | None = None, ocr: OcrEngine | None = None) -> list[dict]:
    """Never raises for a bad image: an unreadable image is itself reported as a warning."""
    try:
        image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    except Exception as exc:  # noqa: BLE001 - any decode failure is a finding, not a crash
        return [asdict(CheckResult("readable", "warn", f"image could not be opened: {type(exc).__name__}"))]
    results = check_size(image, build) + [check_logo(image, build, logo_path)] + check_text(image, build, ocr or NoOcr())
    return [asdict(r) for r in results]


def warnings_from(checks: list[dict]) -> list[str]:
    return [f"{c['name']}: {c['detail']}" for c in checks if c["status"] == "warn"]
