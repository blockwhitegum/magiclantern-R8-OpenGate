# SPDX-License-Identifier: GPL-2.0-or-later
"""Read just enough of a Canon CR3 to distinguish a RAW burst from previews and Dual Pixel."""
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path
import re
from struct import unpack_from


@dataclass(frozen=True)
class RawTrack:
    width: int
    height: int
    bits: int
    frames: int
    firmware: str | None = None
    nominal_fps: str | None = None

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


def _nominal_fps(mdia, stbl, frames):
    """Use only the winning RAW track's uniform media timeline, not a shooting clock."""
    if frames < 2:
        return None
    headers = list(children(mdia, b'mdhd'))
    tables = list(children(stbl, b'stts'))
    if len(headers) != 1 or len(tables) != 1:
        return None
    header, table = headers[0], tables[0]
    if len(header) < 20 or len(table) < 16 or table[0] != 0:
        return None
    if header[0] == 0:
        scale, duration = unpack_from('>II', header, 12)
    elif header[0] == 1 and len(header) >= 32:
        scale, duration = unpack_from('>IQ', header, 20)
    else:
        return None
    entries, = unpack_from('>I', table, 4)
    if not scale or not 1 <= entries <= frames or len(table) != 8 + 8 * entries:
        return None
    count = step = 0
    for i in range(entries):
        run, delta = unpack_from('>II', table, 8 + i * 8)
        if not run or not delta or (step and delta != step):
            return None
        count += run
        step = delta
    if count != frames or count * step != duration:
        return None
    return str(Fraction(scale, step))


def _choose(moov):
    tracks = []
    for mdia in children(moov, b'trak', b'mdia'):
        for stbl in children(mdia, b'minf', b'stbl'):
            t = _track(stbl)
            if t is not None:
                tracks.append((t, mdia, stbl))
    if not tracks:
        raise ValueError('No Canon CMP1 RAW track')
    best, mdia, stbl = max(tracks, key=lambda item: item[0].weight)
    if sum(t.weight == best.weight for t, _, _ in tracks) != 1:
        raise ValueError('Multiple main RAW tracks (e.g. Dual Pixel), not a supported burst')
    return replace(best, nominal_fps=_nominal_fps(mdia, stbl, best.frames))


def _metadata(path: Path):
    # Rolls may be several GB; never read an mdat into memory to count frames.
    end = path.stat().st_size
    brand = False
    moov = None
    media = []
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
            if kind == b'mdat':
                media.append((pos + head, pos + size))
            if kind == b'moov':
                if moov is not None or size > 32 * 1024**2:
                    raise ValueError('Unexpected CR3 movie metadata size/count')
                moov = memoryview(src.read(size - head))
            src.seek(pos + size)
    if not brand or moov is None:
        raise ValueError('Not a Canon CR3 file')
    if _ascii_tag(moov, b'CMT1', 272) != 'Canon EOS R8':
        raise ValueError('Expected EOS R8 camera model in CMT1')
    return moov, media


def inspect(path: Path) -> RawTrack:
    moov, _ = _metadata(path)
    return replace(_choose(moov), firmware=_firmware(moov))


def jpeg_ranges(path: Path):
    """Only the tested R8 roll layout: one 1620x1080 JPEG per chunk, in sample order."""
    moov, media = _metadata(path)
    raw = _choose(moov)
    tracks = []
    for mdia in children(moov, b'trak', b'mdia'):
        for stbl in children(mdia, b'minf', b'stbl'):
            for desc in children(stbl, b'stsd'):
                for entry in children(desc[8:], b'CRAW'):
                    if list(children(entry[82:], b'JPEG')):
                        tracks.append((mdia, stbl, entry))
    if len(tracks) != 1 or not raw.nominal_fps:
        raise ValueError('Expected a timed roll with one embedded JPEG track')
    mdia, stbl, entry = tracks[0]
    if (unpack_from('>HH', entry, 24) != (1620, 1080) or
            _nominal_fps(mdia, stbl, raw.frames) != raw.nominal_fps):
        raise ValueError('Unexpected JPEG size or timing')

    def table(kind, size):
        items = list(children(stbl, kind))
        if len(items) != 1 or len(items[0]) != size or items[0][:4] != bytes(4):
            raise ValueError('Unsupported JPEG sample table')
        return items[0]

    count = raw.frames
    offsets = table(b'co64', 8 + 8 * count)
    sizes = table(b'stsz', 12 + 4 * count)
    if (unpack_from('>4I', table(b'stsc', 20), 4) != (1, 1, 1, 1) or
            unpack_from('>I', offsets, 4)[0] != count or unpack_from('>II', sizes, 4) != (0, count)):
        raise ValueError('Expected one JPEG per chunk and RAW sample')
    spans = []
    end = 0
    for i in range(count):
        pos, = unpack_from('>Q', offsets, 8 + i * 8)
        size, = unpack_from('>I', sizes, 12 + i * 4)
        if (not 4 <= size <= 8 * 1024**2 or pos < end or
                not any(lo <= pos and pos + size <= hi for lo, hi in media)):
            raise ValueError('Overlapping, unordered or out-of-bounds JPEG samples')
        spans.append((pos, size))
        end = pos + size
    return spans
