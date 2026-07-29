# -*- coding: utf-8 -*-
from pathlib import Path

import freetype
import numpy as np
import uharfbuzz as hb
from PIL import Image


FONT_PATH = Path(__file__).resolve().with_name("ysb-din-bold.ttf")
PX = 200
MARGIN = 40
GAP = 20
MIN_WIDTH = 30
MIN_INK = 40

_blob = hb.Blob.from_file_path(str(FONT_PATH))
_face = hb.Face(_blob)
_hbfont = hb.Font(_face)
_scale = PX / _face.upem
_ft = freetype.Face(str(FONT_PATH))
_ft.set_pixel_sizes(0, PX)


def _render(text: str) -> np.ndarray:
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(_hbfont, buf)

    pen_x = 0
    glyphs = []
    for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
        glyphs.append((info.codepoint, pen_x + pos.x_offset * _scale, pos.y_offset * _scale))
        pen_x += pos.x_advance * _scale

    width = int(pen_x) + 2 * MARGIN
    height = PX + 2 * MARGIN
    canvas = np.zeros((height, width), np.uint8)
    baseline = MARGIN + PX

    for glyph_id, glyph_x, glyph_y in glyphs:
        _ft.load_glyph(glyph_id, freetype.FT_LOAD_RENDER)
        bitmap = _ft.glyph.bitmap
        if bitmap.width == 0 or bitmap.rows == 0:
            continue

        bitmap_array = (
            np.array(bitmap.buffer, np.uint8).reshape((bitmap.rows, bitmap.width)) > 127
        )
        offset_x = int(glyph_x) + _ft.glyph.bitmap_left + MARGIN
        offset_y = int(baseline - _ft.glyph.bitmap_top - glyph_y)
        ys, xs = np.where(bitmap_array)
        target_y = offset_y + ys
        target_x = offset_x + xs
        mask = (
            (target_y >= 0)
            & (target_y < height)
            & (target_x >= 0)
            & (target_x < width)
        )
        canvas[target_y[mask], target_x[mask]] = 1

    return canvas


def _square(image: np.ndarray, size: int = 48) -> np.ndarray:
    ys, xs = np.where(image > 0)
    if len(xs) == 0:
        return np.zeros((size, size))

    cropped = image[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    resized = Image.fromarray((cropped * 255).astype("uint8")).resize((size, size))
    return (np.array(resized) > 127).astype(float)


def _groups(image: np.ndarray) -> list[list[int]]:
    columns = (image > 0).sum(axis=0)
    xs = np.where(columns > 0)[0]
    if len(xs) == 0:
        return []

    groups = [[xs[0], xs[0]]]
    for x in xs[1:]:
        if x - groups[-1][1] <= GAP:
            groups[-1][1] = x
        else:
            groups.append([x, x])
    return groups


_DIGIT_TEMPLATES = {str(digit): _square(_render(str(digit))) for digit in range(10)}


def _classify(segment: np.ndarray) -> str:
    return min(
        _DIGIT_TEMPLATES,
        key=lambda digit: ((_square(segment) - _DIGIT_TEMPLATES[digit]) ** 2).sum(),
    )


def decode_encrypted_number(text: str) -> str:
    """Decode one encrypted numeric text span and return digits only."""
    text = (text or "").strip()
    if not text:
        return ""

    image = _render(text)
    digits = []
    for x0, x1 in _groups(image):
        if (x1 - x0 + 1) < MIN_WIDTH:
            continue

        segment = image[:, x0 : x1 + 1]
        if segment.sum() < MIN_INK:
            continue

        digits.append(_classify(segment))

    return "".join(digits)


__all__ = ["decode_encrypted_number"]
