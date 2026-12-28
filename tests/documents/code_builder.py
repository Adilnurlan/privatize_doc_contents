"""QR codes with invented contents, drawn the ways documents hold them."""

from __future__ import annotations

from typing import Any

import numpy as np
import pymupdf
import zxingcpp

Pixels = np.ndarray[Any, np.dtype[np.uint8]]


def code_pixels(content: str | bytes, scale: int = 8) -> Pixels:
    """A code with its quiet zone, ``scale`` pixels for a module."""
    made = zxingcpp.create_barcode(content, zxingcpp.BarcodeFormat.QRCode)
    return np.array(zxingcpp.write_barcode_to_image(made, scale=scale), dtype=np.uint8)


def torn(pixels: Pixels) -> Pixels:
    """The code with its middle gone: there for anyone to see, and not to be read."""
    broken = pixels.copy()
    size = len(broken)
    third = size // 3
    middle = slice(size // 2 - third // 2, size // 2 + third)
    broken[middle, middle] = 255
    return broken


def png(pixels: Pixels, kind: str = "png") -> bytes:
    grey = pymupdf.Pixmap(pymupdf.csGRAY, pixels.shape[1], pixels.shape[0], pixels.tobytes(), False)
    return bytes(grey.tobytes(kind))


def put_picture(page: Any, box: tuple[float, float, float, float], pixels: Pixels) -> None:
    page.insert_image(box, stream=png(pixels))


def put_drawing(page: Any, box: tuple[float, float, float, float], content: str) -> None:
    """The code as filled squares, as programs that make invoices draw it."""
    modules = code_pixels(content, scale=1) < 128
    size = (box[2] - box[0]) / len(modules)
    shape = page.new_shape()
    for row, column in zip(*np.nonzero(modules), strict=True):
        x, y = box[0] + column * size, box[1] + row * size
        shape.draw_rect((x, y, x + size, y + size))
    shape.finish(color=None, fill=(0, 0, 0))
    shape.commit()


def on_sheet(pixels: Pixels, width: int = 1200, height: int = 900, at: int = 200) -> Pixels:
    """The code on a white sheet, its corner at ``at`` from the left and the top."""
    sheet = np.full((height, width), 255, dtype=np.uint8)
    sheet[at : at + len(pixels), at : at + len(pixels)] = pixels
    return sheet
