"""Small stdlib-only helpers for the project's RGBA PNG tooling.

The generated-asset scripts intentionally avoid Pillow.  These helpers cover the
narrow PNG shape used by the pipeline: 8-bit, non-interlaced RGBA images with
standard PNG scanline filters.
"""

from __future__ import annotations

import binascii
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterable

PNG_SIG = b"\x89PNG\r\n\x1a\n"
PNG_SIGNATURE = PNG_SIG


@dataclass
class RgbaImage:
    width: int
    height: int
    pixels: bytearray


@dataclass(frozen=True)
class PngRowsImage:
    width: int
    height: int
    channels: int
    rows: list[bytes]


def crc32(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


def png_chunk(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc32(kind + payload))


def write_chunk(f: BinaryIO, chunk_type: bytes, data: bytes) -> None:
    f.write(struct.pack(">I", len(data)))
    f.write(chunk_type)
    f.write(data)
    crc = binascii.crc32(chunk_type)
    crc = binascii.crc32(data, crc) & 0xFFFFFFFF
    f.write(struct.pack(">I", crc))


def read_chunks(path: Path) -> Iterable[tuple[bytes, bytes]]:
    with path.open("rb") as f:
        sig = f.read(8)
        if sig != PNG_SIG:
            raise ValueError(f"{path} is not a PNG")
        while True:
            raw_len = f.read(4)
            if len(raw_len) != 4:
                raise ValueError(f"{path} ended before IEND")
            length = struct.unpack(">I", raw_len)[0]
            chunk_type = f.read(4)
            data = f.read(length)
            crc = f.read(4)
            if len(chunk_type) != 4 or len(data) != length or len(crc) != 4:
                raise ValueError(f"{path} has truncated PNG chunk")
            expected_crc = binascii.crc32(chunk_type)
            expected_crc = binascii.crc32(data, expected_crc) & 0xFFFFFFFF
            actual_crc = struct.unpack(">I", crc)[0]
            if actual_crc != expected_crc:
                raise ValueError(f"{path} chunk {chunk_type!r} has bad CRC")
            yield chunk_type, data
            if chunk_type == b"IEND":
                break


def paeth_predictor(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


# Short alias used by older atlas code.
paeth = paeth_predictor


def load_rgba_png(path: Path) -> RgbaImage:
    width = height = bit_depth = color_type = interlace = None
    idat_parts: list[bytes] = []
    for chunk_type, data in read_chunks(path):
        if chunk_type == b"IHDR":
            width, height, bit_depth, color_type, _compression, _filter, interlace = struct.unpack(">IIBBBBB", data)
        elif chunk_type == b"IDAT":
            idat_parts.append(data)
    if width is None or height is None:
        raise ValueError(f"{path} missing IHDR")
    if bit_depth != 8 or color_type != 6 or interlace != 0:
        raise ValueError(f"{path} must be non-interlaced RGBA8 PNG, got bit_depth={bit_depth} color_type={color_type} interlace={interlace}")

    raw = zlib.decompress(b"".join(idat_parts))
    stride = width * 4
    expected = (stride + 1) * height
    if len(raw) != expected:
        raise ValueError(f"{path} decompressed to {len(raw)} bytes, expected {expected}")

    pixels = bytearray(width * height * 4)
    prev = bytearray(stride)
    pos = 0
    out = 0
    for _y in range(height):
        filter_type = raw[pos]
        pos += 1
        scan = bytearray(raw[pos:pos + stride])
        pos += stride
        if filter_type == 0:
            pass
        elif filter_type == 1:
            for i in range(stride):
                scan[i] = (scan[i] + (scan[i - 4] if i >= 4 else 0)) & 0xFF
        elif filter_type == 2:
            for i in range(stride):
                scan[i] = (scan[i] + prev[i]) & 0xFF
        elif filter_type == 3:
            for i in range(stride):
                left = scan[i - 4] if i >= 4 else 0
                scan[i] = (scan[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif filter_type == 4:
            for i in range(stride):
                a = scan[i - 4] if i >= 4 else 0
                b = prev[i]
                c = prev[i - 4] if i >= 4 else 0
                scan[i] = (scan[i] + paeth(a, b, c)) & 0xFF
        else:
            raise ValueError(f"unsupported PNG filter {filter_type}")
        pixels[out:out + stride] = scan
        out += stride
        prev = scan
    return RgbaImage(width, height, pixels)


def write_rgba_png(path: Path, image: RgbaImage) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stride = image.width * 4
    raw = bytearray((stride + 1) * image.height)
    src = 0
    dst = 0
    for _y in range(image.height):
        raw[dst] = 0
        dst += 1
        raw[dst:dst + stride] = image.pixels[src:src + stride]
        dst += stride
        src += stride
    with path.open("wb") as f:
        f.write(PNG_SIG)
        write_chunk(f, b"IHDR", struct.pack(">IIBBBBB", image.width, image.height, 8, 6, 0, 0, 0))
        write_chunk(f, b"IDAT", zlib.compress(bytes(raw), level=9))
        write_chunk(f, b"IEND", b"")


def read_png_rgba(path: Path) -> tuple[int, int, bytearray]:
    data = path.read_bytes()
    if not data.startswith(PNG_SIG):
        raise ValueError(f"{path} is not a PNG")
    pos = len(PNG_SIG)
    width = height = color_type = bit_depth = interlace = None
    idat = []
    while pos < len(data):
        size = struct.unpack(">I", data[pos:pos+4])[0]
        kind = data[pos+4:pos+8]
        payload = data[pos+8:pos+8+size]
        pos += 12 + size
        if kind == b"IHDR":
            width, height, bit_depth, color_type, _, _, interlace = struct.unpack(">IIBBBBB", payload)
        elif kind == b"IDAT":
            idat.append(payload)
        elif kind == b"IEND":
            break
    if bit_depth != 8 or color_type != 6 or interlace != 0 or width is None or height is None:
        raise ValueError(f"{path} must be non-interlaced RGBA8 PNG")
    raw = bytearray(zlib.decompress(b"".join(idat)))
    stride = width * 4
    out = bytearray(width * height * 4)
    prev = bytearray(stride)
    src = dst = 0
    for _y in range(height):
        filter_type = raw[src]; src += 1
        scan = bytearray(raw[src:src+stride]); src += stride
        for i in range(stride):
            left = scan[i-4] if i >= 4 else 0
            up = prev[i]
            up_left = prev[i-4] if i >= 4 else 0
            if filter_type == 1: scan[i] = (scan[i] + left) & 255
            elif filter_type == 2: scan[i] = (scan[i] + up) & 255
            elif filter_type == 3: scan[i] = (scan[i] + ((left + up) >> 1)) & 255
            elif filter_type == 4:
                p = left + up - up_left
                pa, pb, pc = abs(p-left), abs(p-up), abs(p-up_left)
                scan[i] = (scan[i] + (left if pa <= pb and pa <= pc else up if pb <= pc else up_left)) & 255
            elif filter_type != 0:
                raise ValueError(f"unsupported PNG filter {filter_type} in {path}")
        out[dst:dst+stride] = scan
        dst += stride
        prev = scan
    return width, height, out


def write_png_rgba(path: Path, width: int, height: int, pixels: bytearray) -> None:
    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)
        raw.extend(pixels[y*stride:(y+1)*stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    path.write_bytes(PNG_SIG + png_chunk(b"IHDR", ihdr) + png_chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + png_chunk(b"IEND", b""))


def read_png_rows(path: str) -> PngRowsImage:
    data = open(path, "rb").read()
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError(f"{path}: not a PNG file")

    pos = len(PNG_SIGNATURE)
    width = height = bit_depth = color_type = None
    idat_chunks: list[bytes] = []
    while pos < len(data):
        if pos + 8 > len(data):
            raise ValueError(f"{path}: truncated PNG chunk header")
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        chunk_type = data[pos + 4 : pos + 8]
        payload_start = pos + 8
        payload_end = payload_start + length
        if payload_end + 4 > len(data):
            raise ValueError(f"{path}: truncated PNG chunk payload")
        payload = data[payload_start:payload_end]
        pos = payload_end + 4
        if chunk_type == b"IHDR":
            width, height, bit_depth, color_type, compression, filter_method, interlace = struct.unpack(
                ">IIBBBBB", payload
            )
            if bit_depth != 8 or compression != 0 or filter_method != 0 or interlace != 0:
                raise ValueError(f"{path}: unsupported PNG encoding")
        elif chunk_type == b"IDAT":
            idat_chunks.append(payload)
        elif chunk_type == b"IEND":
            break

    if width is None or height is None or color_type is None or not idat_chunks:
        raise ValueError(f"{path}: missing IHDR or IDAT")
    channels_by_color_type = {6: 4}
    channels = channels_by_color_type.get(color_type)
    if channels is None:
        raise ValueError(f"{path}: expected 8-bit RGBA PNG, got color_type={color_type}")

    raw = zlib.decompress(b"".join(idat_chunks))
    row_stride = width * channels
    rows: list[bytes] = []
    previous = bytearray(row_stride)
    cursor = 0
    for _y in range(height):
        filter_type = raw[cursor]
        cursor += 1
        row = bytearray(raw[cursor : cursor + row_stride])
        cursor += row_stride
        for i in range(row_stride):
            left = row[i - channels] if i >= channels else 0
            up = previous[i]
            up_left = previous[i - channels] if i >= channels else 0
            if filter_type == 0:
                pass
            elif filter_type == 1:
                row[i] = (row[i] + left) & 0xFF
            elif filter_type == 2:
                row[i] = (row[i] + up) & 0xFF
            elif filter_type == 3:
                row[i] = (row[i] + ((left + up) // 2)) & 0xFF
            elif filter_type == 4:
                row[i] = (row[i] + paeth_predictor(left, up, up_left)) & 0xFF
            else:
                raise ValueError(f"{path}: unsupported PNG filter={filter_type}")
        rows.append(bytes(row))
        previous = row
    return PngRowsImage(width=width, height=height, channels=channels, rows=rows)


def png_size(path: Path) -> tuple[int, int]:
    with path.open("rb") as f:
        header = f.read(24)
    if len(header) < 24 or header[:8] != PNG_SIG or header[12:16] != b"IHDR":
        raise ValueError(f"not a PNG with IHDR header: {path}")
    return struct.unpack(">II", header[16:24])
