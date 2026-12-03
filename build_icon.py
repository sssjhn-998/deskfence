import struct
import sys
from pathlib import Path

from PyQt6.QtCore import QBuffer, QIODeviceBase
from PyQt6.QtWidgets import QApplication

from icons import render_app_icon

app = QApplication([])
sizes = (16, 24, 32, 48, 64, 128, 256)
images = []
for size in sizes:
    buffer = QBuffer()
    buffer.open(QIODeviceBase.OpenModeFlag.WriteOnly)
    if not render_app_icon(size).save(buffer, 'PNG'):
        raise RuntimeError(f'Unable to render {size}px icon')
    images.append(bytes(buffer.data()))

header = struct.pack('<HHH', 0, 1, len(images))
entries = []
offset = len(header) + 16 * len(images)
for size, pixels in zip(sizes, images):
    dimension = size % 256
    entries.append(struct.pack('<BBBBHHII', dimension, dimension, 0, 0, 1, 32, len(pixels), offset))
    offset += len(pixels)
Path(sys.argv[1]).write_bytes(header + b''.join(entries) + b''.join(images))
