"""Bounded image transforms. Never modify the source bytes or preview."""

import struct

import cv2 as cv
import numpy as np
from PIL import Image, ImageOps

from src.errors import InvalidDocument

cv.setNumThreads(1)
PARTS = b"FG-PHOTOS-1\x00"


def pack_photos(parts):
    if not 2 <= len(parts) <= 6 or sum(map(len, parts)) > 12 * 1024**2:
        raise InvalidDocument("Choose 2–6 photos totalling at most 12 MiB.")
    if any(p.startswith((b"%PDF", PARTS)) for p in parts):
        raise InvalidDocument("Combine photos only. Upload a PDF separately.")
    return PARTS + b"".join(struct.pack(">I", len(p)) + p for p in parts)


def unpack_photos(data):
    offset = len(PARTS)
    while offset < len(data):
        length = int.from_bytes(data[offset : offset + 4], "big")
        offset += 4
        yield data[offset : offset + length]
        offset += length


def render_photos(data, render):
    pages = []
    for part in unpack_photos(data):
        page = render(part)
        page.thumbnail((1600, 2200))
        pages.append(page)
    width = max(p.width for p in pages)
    out = Image.new("RGB", (width, sum(p.height for p in pages)), "white")
    y = 0
    boxes = []
    for page in pages:
        out.paste(page, (0, y))
        boxes.append((0, y, page.width, y + page.height))
        y += page.height
    out.info["photo_parts"] = boxes
    return out


def straighten(gray):
    """Rectify a large, convex paper boundary on a contrasting surface."""
    h, w = gray.shape
    scale = min(1, 900 / max(h, w))
    small = cv.resize(gray, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA)
    blurred = cv.GaussianBlur(small, (5, 5), 0)
    _, mask = cv.threshold(blurred, 0, 255, cv.THRESH_BINARY | cv.THRESH_OTSU)
    contours, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
    for c in sorted(contours, key=cv.contourArea, reverse=True)[:3]:
        if not 0.22 < cv.contourArea(c) / small.size < 0.97:
            continue
        poly = cv.approxPolyDP(c, 0.025 * cv.arcLength(c, True), True)
        if len(poly) != 4 or not cv.isContourConvex(poly):
            continue
        pts = poly.reshape(4, 2).astype(np.float32) / scale
        sums = pts.sum(axis=1)
        diff = pts[:, 0] - pts[:, 1]
        idx = [sums.argmin(), diff.argmax(), sums.argmax(), diff.argmin()]
        if len(set(idx)) != 4:
            continue
        src = pts[idx]
        edges = np.linalg.norm(src - np.roll(src, -1, axis=0), axis=1)
        width, height = int(max(edges[::2])), int(max(edges[1::2]))
        if min(width, height) < 80 or width * height > gray.size * 1.5:
            continue
        dest = np.float32(
            [[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]]
        )
        return cv.warpPerspective(
            gray,
            cv.getPerspectiveTransform(src, dest),
            (width, height),
            borderValue=255,
        )
    return gray


def enhance(image):
    gray = image.convert("L")
    gray.thumbnail((2100, 3200))
    if min(gray.size) < 80:
        return gray
    paper = straighten(np.asarray(gray))
    h, w = paper.shape
    # Estimate illumination at a coarse resolution to suppress thermal-paper shadows.
    small = cv.resize(
        paper, (max(1, w // 12), max(1, h // 12)), interpolation=cv.INTER_AREA
    )
    bg = cv.GaussianBlur(cv.dilate(small, np.ones((5, 5), np.uint8)), (9, 9), 0)
    level = cv.divide(paper, cv.resize(bg, (w, h)), scale=250)
    normalized = ImageOps.autocontrast(Image.fromarray(level), cutoff=(0.2, 0))
    ink = cv.threshold(
        np.asarray(normalized), 0, 255, cv.THRESH_BINARY_INV | cv.THRESH_OTSU
    )[1]
    lines = cv.HoughLinesP(
        ink,
        1,
        np.pi / 360,
        threshold=max(30, w // 9),
        minLineLength=w // 6,
        maxLineGap=w // 35,
    )
    if lines is not None:
        angles = [
            np.degrees(np.arctan2(float(y2 - y1), float(x2 - x1)))
            for x1, y1, x2, y2 in lines.reshape(-1, 4)
            if x2 > x1 and abs(y2 - y1) < 0.22 * (x2 - x1)
        ]
        if len(angles) >= 3:
            angle = float(np.median(angles))
            if 0.35 < abs(angle) < 12:
                return normalized.rotate(
                    angle, Image.Resampling.BICUBIC, expand=True, fillcolor=255
                )
    return normalized


def qr_views(image):
    yield image
    gray = image.convert("L")
    gray.thumbnail((1800, 2400))
    w, h = gray.size
    if min(w, h) < 16:
        return
    yield ImageOps.autocontrast(gray)
    for top in (h // 2, 0):
        region = gray.crop((0, top, w, min(h, top + 3 * h // 5)))
        region = ImageOps.contain(region, (min(2000, w * 2), 1800))
        yield region
        yield region.transpose(Image.Transpose.ROTATE_90)
    for left in (0, w * 2 // 5):
        crop = gray.crop((left, h // 2, min(w, left + 3 * w // 5), h))
        yield ImageOps.autocontrast(crop).rotate(
            -5 if left else 5, expand=True, fillcolor=255
        )
