"""Compile or check Calendot's native assets using the project's PySide6.

Read-only when run without --out. Output must go to a NEW directory.
The root is the parent of tools/, both here in assets/ and in the app repo.
"""
from __future__ import annotations

import argparse
import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[1]
ART = Path("packaging")
ANDROID = Path("android/app/src/main/res/drawable-nodpi/app_icon.png")
DOCS = Path("docs/assets/calendot.png")
SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
ICO_ENTRY = struct.Struct("<BBBBHHII")


def render(size: int) -> QImage:
    source = "calendot-small.svg" if size <= 24 else "calendot.svg"
    svg = QSvgRenderer(str(ROOT / ART / source))
    if not svg.isValid():
        raise ValueError(source)
    image = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    # Fix the resolution metadata at 96 dpi, even under an offscreen QApplication.
    image.setDotsPerMeterX(3780)
    image.setDotsPerMeterY(3780)
    image.fill(Qt.transparent)
    with QPainter(image) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        svg.render(painter)
    return image


def png(image: QImage) -> bytes:
    buffer = QBuffer()
    if not buffer.open(QIODevice.WriteOnly) or not image.save(buffer, "PNG"):
        raise OSError("PNG encoder unavailable")
    return bytes(buffer.data())


def ico() -> bytes:
    header = struct.pack("<HHH", 0, 1, len(SIZES))
    offset = len(header) + ICO_ENTRY.size * len(SIZES)
    entries, frames = [], []
    for size in SIZES:
        data = png(render(size))
        dim = 0 if size == 256 else size
        entries.append(ICO_ENTRY.pack(dim, dim, 0, 0, 1, 32, len(data), offset))
        frames.append(data)
        offset += len(data)
    return b"".join([header, *entries, *frames])


def write_new(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=False)
    for path, size in [(ART / "icon.png", 1024), (ANDROID, 512), (DOCS, 256)]:
        target = out / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(png(render(size)))
    (out / ART / "icon.ico").write_bytes(ico())


def check_frame(data: bytes, size: int) -> None:
    image = QImage.fromData(data, "PNG")
    if image.isNull() or (image.width(), image.height()) != (size, size):
        raise ValueError(f"Invalid PNG frame {size}")
    if image.pixelColor(0, 0).alpha() or image.pixelColor(size // 2, size // 2).alpha() != 255:
        raise ValueError(f"Invalid alpha channel at {size}")
    # Interior points avoid platform-specific antialiasing around paths.
    for x, y, rgb in [(0.50, 0.17, "#253c5a"), (0.40, 0.43, "#fe8837"),
                      (0.65, 0.65, "#ffffff"), (0.19, 0.51, "#fdce9e"),
                      (0.33, 0.694, "#d85c21"), (0.80, 0.78, "#f75a22"),
                      (0.50, 0.50, "#e0571b")]:
        if size >= 128 and image.pixelColor(int(x * size), int(y * size)).name() != rgb:
            raise ValueError(f"Unexpected color in {size}px frame at {x}, {y}")


def verify(root: Path) -> None:
    for path, size in [(ART / "icon.png", 1024), (ANDROID, 512), (DOCS, 256)]:
        check_frame((root / path).read_bytes(), size)
    data = (root / ART / "icon.ico").read_bytes()
    if struct.unpack_from("<HHH", data) != (0, 1, len(SIZES)):
        raise ValueError("Invalid ICO header")
    for i, size in enumerate(SIZES):
        entry = ICO_ENTRY.unpack_from(data, 6 + i * ICO_ENTRY.size)
        w, h, _, _, planes, bits, length, offset = entry
        if (w or 256, h or 256, planes, bits) != (size, size, 1, 32):
            raise ValueError(f"Invalid ICO entry {i}")
        check_frame(data[offset:offset + length], size)
    print("Calendot 06B: 3 PNG files and 10 ICO frames passed the asset checks.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="Compile assets to a new directory, then check them.")
    args = parser.parse_args()
    if args.out is not None:
        write_new(args.out)
    verify(args.out or ROOT)
