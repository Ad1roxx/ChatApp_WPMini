"""S7: synthetic scans of born-digital PDFs, at the four levels of s7-ocr-rule.txt. No calls; deterministic.

Each page of a born-digital PDF is rendered to an image, degraded for its level, and put back as a page that is
only an image: no text layer, which is what a real scan or a phone photo of a page gives. The born-digital page's
own text is the ground truth OCR is measured against.

Levels (s7-ocr-rule.txt, WHAT IS MEASURED):
- clean: 300 dpi, nothing else;
- scan: 200 dpi, turned 1 degree, light noise, light JPEG compression;
- poor: 150 dpi, turned 3 degrees, heavier noise, a slight blur, stronger JPEG compression;
- phone: 200 dpi, a perspective skew, uneven lighting (one side darker), a slight blur, JPEG compression.
"""

from __future__ import annotations

import io
import random

import numpy as np
import pymupdf
from PIL import Image, ImageFilter

SEED = 20261126
LEVELS = {
    "clean": {"dpi": 300},
    "scan": {"dpi": 200, "rotate": 1.0, "noise": 8, "jpeg": 85},
    "poor": {"dpi": 150, "rotate": 3.0, "noise": 18, "blur": 0.8, "jpeg": 60},
    "phone": {"dpi": 200, "skew": 0.06, "light": 0.55, "blur": 0.6, "jpeg": 70},
}


def _perspective(img: Image.Image, amount: float, rng: random.Random) -> Image.Image:
    """As if the phone were tilted: the top edge narrower than the bottom, a little off-centre."""
    w, h = img.size
    dx = amount * w
    shift = rng.uniform(-0.3, 0.3) * dx
    # PIL's PERSPECTIVE maps output to input with 8 coefficients; solve them from four corner pairs.
    src = [(dx + shift, 0), (w - dx + shift, 0), (w, h), (0, h)]
    dst = [(0, 0), (w, 0), (w, h), (0, h)]
    a = []
    b = []
    for (x, y), (u, v) in zip(src, dst):
        a.append([u, v, 1, 0, 0, 0, -x * u, -x * v])
        a.append([0, 0, 0, u, v, 1, -y * u, -y * v])
        b += [x, y]
    coeffs = np.linalg.solve(np.array(a, dtype=float), np.array(b, dtype=float))
    return img.transform((w, h), Image.PERSPECTIVE, tuple(coeffs), resample=Image.BICUBIC, fillcolor=255)


def degrade(img: Image.Image, level: str, rng: random.Random) -> Image.Image:
    spec = LEVELS[level]
    img = img.convert("L")
    if spec.get("rotate"):
        angle = spec["rotate"] * rng.choice([-1, 1])
        img = img.rotate(angle, resample=Image.BICUBIC, expand=False, fillcolor=255)
    if spec.get("skew"):
        img = _perspective(img, spec["skew"], rng)
    a = np.asarray(img, dtype=np.float32)
    if spec.get("light"):
        # Uneven lighting: from full brightness on one side down to `light` of it on the other.
        ramp = np.linspace(1.0, spec["light"], a.shape[1], dtype=np.float32)
        a = a * (ramp if rng.random() < 0.5 else ramp[::-1])[None, :]
    if spec.get("noise"):
        nprng = np.random.default_rng(rng.randrange(2**32))
        a = a + nprng.normal(0, spec["noise"], a.shape).astype(np.float32)
    img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8), "L")
    if spec.get("blur"):
        img = img.filter(ImageFilter.GaussianBlur(spec["blur"]))
    if spec.get("jpeg"):
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=spec["jpeg"])
        img = Image.open(io.BytesIO(buf.getvalue())).convert("L")
    return img


def scan_of(pdf: bytes, level: str, *, seed: int = SEED, key: str = "") -> tuple[bytes, list[str]]:
    """The scanned twin of a born-digital PDF at `level`, and the text of each of its pages (the ground truth)."""
    rng = random.Random(f"{seed}|{level}|{key}")
    src = pymupdf.open(stream=pdf, filetype="pdf")
    out = pymupdf.open()
    truth = []
    try:
        for page in src:
            truth.append(page.get_text("text"))
            pix = page.get_pixmap(dpi=LEVELS[level]["dpi"], colorspace=pymupdf.csGRAY, alpha=False)
            img = degrade(Image.frombytes("L", (pix.width, pix.height), pix.samples), level, rng)
            buf = io.BytesIO()
            img.save(buf, "PNG")
            new = out.new_page(width=page.rect.width, height=page.rect.height)
            new.insert_image(new.rect, stream=buf.getvalue())
        return out.tobytes(deflate=True), truth
    finally:
        src.close()
        out.close()
