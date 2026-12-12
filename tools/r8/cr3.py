# SPDX-License-Identifier: GPL-2.0-or-later
"""Read just enough of a Canon CR3 to distinguish a RAW burst from previews and Dual Pixel."""
from dataclasses import dataclass, replace
import re
from pathlib import Path
from struct import unpack_from


@dataclass(frozen=True)
class RawTrack:
    width: int
    height: int
    bits: int
    frames: int
    firmware: str | None = None

    @property
    def weight(self):
        # Match LibRaw's choice; a small CMP1 track may accompany the real one.
        return self.width * self.height * self.bits


def boxes(data, start=0):
    """Iterate over siblings in ONE bounded metadata region, not an mdat."""
    while start < len(data):
        if len(data) - start < 8:
            raise ValueError('Truncated CR3 box header')
        size, kind = unpack_from('>I4s', data, start)
        head = 8
        if size == 1:
            if len(data) - start < 16:
                raise ValueError('Truncated extended size')
            size, = unpack_from('>Q', data, start + 8)
            head = 16
        elif size == 0:
            size = len(data) - start
        if not head <= size <= len(data) - start:
            raise ValueError('Invalid CR3 box extent')
        yield kind, data[start+head:start+size]
        start += size


def children(data, *path):
    for kind, payload in boxes(data):
        if kind == path[0]:
            if len(path) == 1:
                yield payload
            else:
                yield from children(payload, *path[1:])


def _ascii_tag(moov, box, wanted):
    # Read only a named ASCII tag, not the rest of the camera metadata.
    for uuid in children(moov, b'uuid'):
        if bytes(uuid[:16]) != bytes.fromhex('85c0b687820f11e08111f4ce462b6a48'):
            continue
        for tiff in children(uuid[16:], box):
            order = {b'II*\0': '<', b'MM\0*': '>'}.get(bytes(tiff[:4]))
            if not order or len(tiff) < 8:
                continue
            pos, = unpack_from(order+'I', tiff, 4)
            if pos + 2 > len(tiff):
                raise ValueError('Missing camera IFD')
            count, = unpack_from(order+'H', tiff, pos)
            if pos + 2 + 12 * count > len(tiff):
                raise ValueError('Truncated camera IFD')
            for n in range(count):
                tag, fmt, length, off = unpack_from(order+'HHII', tiff, pos+2+12*n)
                if tag == wanted and fmt == 2 and 4 < length <= 128 and off + length <= len(tiff):
                    return bytes(tiff[off:off+length]).split(b'\0')[0].decode('ascii').strip()
    return None


def _firmware(moov):
    # Old single photos can predate the camera's current firmware. This is a
    # hint from the file, not proof of the firmware installed on any camera.
    try:
        label = _ascii_tag(moov, b'CMT3', 7) or ''
    except ValueError:
        return None
    version = re.fullmatch(r'Firmware Version ([0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3})', label)
    return version.group(1) if version else None


def _track(stbl):
    raw = []
    for desc in children(stbl, b'stsd'):
        for entry in children(desc[8:], b'CRAW'):
            for cmp1 in children(entry[82:], b'CMP1'):
                if len(cmp1) < 25:
                    raise ValueError('Truncated CMP1')
                w, h = unpack_from('>II', cmp1, 8)
                bits = cmp1[24]
                if not (0 < w <= 16384 and 0 < h <= 16384 and 1 <= bits <= 16):
                    raise ValueError('Invalid RAW raster')
                raw.append((w, h, bits))
    if not raw:
        return None  # HEVC/JPEG preview, metadata, audio, ...
    tables = list(children(stbl, b'stsz'))
    if len(raw) != 1 or len(tables) != 1 or len(tables[0]) < 12:
        raise ValueError('Ambiguous or missing RAW sample table')
    fixed, count = unpack_from('>II', tables[0], 4)
    if not 1 <= count <= 10000 or (not fixed and len(tables[0]) < 12 + 4 * count):
        raise ValueError('Invalid RAW sample count or table length')
    return RawTrack(*raw[0], count)


def _choose(moov):
    tracks = [t for stbl in children(moov, b'trak', b'mdia', b'minf', b'stbl')
              if (t := _track(stbl)) is not None]
    if not tracks:
        raise ValueError('No Canon CMP1 RAW track')
    best = max(tracks, key=lambda t: t.weight)
    if sum(t.weight == best.weight for t in tracks) != 1:
        raise ValueError('Multiple main RAW tracks (e.g. Dual Pixel), not a supported burst')
    return best


def inspect(path: Path) -> RawTrack:
    # Rolls may be several GB; never read an mdat into memory to count frames.
    end = path.stat().st_size
    brand = False
    moov = None
    with path.open('rb') as src:
        while src.tell() < end:
            pos = src.tell()
            header = src.read(16)
            if len(header) < 8:
                raise ValueError('Truncated CR3 file header')
            size, kind = unpack_from('>I4s', header)
            head = 8
            if size == 1:
                if len(header) < 16:
                    raise ValueError('Truncated CR3 extended header')
                size, = unpack_from('>Q', header, 8)
                head = 16
            elif not size:
                size = end - pos
            if size < head or pos + size > end:
                raise ValueError('Truncated or invalid top-level CR3 box')
            src.seek(pos + head)
            if kind == b'ftyp' and size >= head + 4:
                brand = src.read(4) == b'crx '
            if kind == b'moov':
                if moov is not None or size > 32 * 1024**2:
                    raise ValueError('Unexpected CR3 movie metadata size/count')
                moov = memoryview(src.read(size - head))
            src.seek(pos + size)
    if not brand or moov is None:
        raise ValueError('Not a Canon CR3 file')
    if _ascii_tag(moov, b'CMT1', 272) != 'Canon EOS R8':
        raise ValueError('Expected EOS R8 camera model in CMT1')
    return replace(_choose(moov), firmware=_firmware(moov))
