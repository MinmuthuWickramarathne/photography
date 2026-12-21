"""Resize photos for the web without losing their HDR.

Lightroom's HDR JPEG export (and Android's "Ultra HDR") stores two pictures in one file:
the normal (SDR) picture you graded, and a small "gain map" that tells an HDR screen how
much brighter each area may go. The gain map's settings live in a couple of tiny metadata
blocks (Adobe hdrgm XMP and/or ISO 21496-1), and they don't depend on the image size.

So to make a smaller copy we resize the picture and the gain map together, then put your
original gain-map settings back unchanged and link the two pictures with a fresh MPF index.
Browsers that understand gain maps (Chrome, Edge, Safari) show the HDR version on HDR
screens; every other browser simply shows the normal picture.
"""
import io
import struct

from PIL import Image

TRANSPOSE = {2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180,
             4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE,
             6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE, 8: Image.Transpose.ROTATE_90}
XMP_ID = b"http://ns.adobe.com/xap/1.0/\x00"
ISO_ID = b"urn:iso:std:iso:ts:21496:-1"
PRIMARY_XMP = XMP_ID + (
    b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
    b'<rdf:Description rdf:about="" xmlns:hdrgm="http://ns.adobe.com/hdr-gain-map/1.0/" hdrgm:Version="1.0"/>'
    b"</rdf:RDF></x:xmpmeta>")
MPF_SEGMENT_LEN = 90  # FF E2, length, "MPF\0", 82-byte index


def segments(data, start=0):
    """Marker segments of the JPEG beginning at `start`, up to the image data: (position, marker, payload)."""
    out, i = [], start + 2
    while i + 4 <= len(data) and data[i] == 0xFF:
        marker = data[i + 1]
        if marker in (0xDA, 0xD9):
            break
        length = struct.unpack(">H", data[i + 2:i + 4])[0]
        out.append((i, marker, data[i + 4:i + 2 + length]))
        i += 2 + length
    return out


def segment(marker, payload):
    return b"\xff" + bytes([marker]) + struct.pack(">H", len(payload) + 2) + payload


def find_gainmap(data):
    """(gain map JPEG bytes, its metadata segments, MP attributes) if the file carries a gain map."""
    for pos, marker, payload in segments(data):
        if marker != 0xE2 or payload[:4] != b"MPF\x00":
            continue
        tiff, base = payload[4:], pos + 8
        e = "<" if tiff[:2] == b"II" else ">"
        ifd = struct.unpack(e + "I", tiff[4:8])[0]
        for k in range(struct.unpack(e + "H", tiff[ifd:ifd + 2])[0]):
            tag, _, count, value = struct.unpack(e + "HHII", tiff[ifd + 2 + 12 * k:ifd + 14 + 12 * k])
            if tag != 0xB002 or count < 32:
                continue
            entries = [struct.unpack(e + "IIIHH", tiff[value + 16 * j:value + 16 * j + 16]) for j in range(count // 16)]
            attr2, size2, offset2 = entries[1][:3]
            gain = data[base + offset2:base + offset2 + size2]
            if gain[:2] != b"\xff\xd8":
                return None
            meta = [(m, p) for _, m, p in segments(gain)
                    if (m == 0xE1 and p.startswith(XMP_ID) and b"hdr-gain-map" in p) or (m == 0xE2 and p.startswith(ISO_ID))]
            return (gain, meta, (entries[0][0], attr2)) if meta else None
    return None


def mpf_segment(primary_len, gain_len, gain_offset, attrs):
    index = b"MM\x00\x2a" + struct.pack(">I", 8) + struct.pack(">H", 3)
    index += struct.pack(">HHI", 0xB000, 7, 4) + b"0100"          # MP format version
    index += struct.pack(">HHII", 0xB001, 4, 1, 2)                 # two images
    index += struct.pack(">HHII", 0xB002, 7, 32, 50)               # entries start at offset 50
    index += struct.pack(">I", 0)
    index += struct.pack(">IIIHH", attrs[0], primary_len, 0, 0, 0)
    index += struct.pack(">IIIHH", attrs[1], gain_len, gain_offset, 0, 0)
    return segment(0xE2, b"MPF\x00" + index)


def upright(img, orientation):
    return img.transpose(TRANSPOSE[orientation]) if orientation in TRANSPOSE else img


def load(path):
    """Open a photo: (upright SDR picture as RGB, EXIF, raw bytes)."""
    data = open(path, "rb").read()
    im = Image.open(io.BytesIO(data))
    exif = im.getexif()
    icc = im.info.get("icc_profile")
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        flat = Image.new("RGB", im.size, (255, 255, 255))
        flat.paste(im, mask=im.split()[-1])
        im = flat
    return upright(im.convert("RGB"), exif.get(274, 1)), exif, icc, data


def web_copies(path, outputs, crop=None, quality=84):
    """Write resized JPEG copies of `path`. outputs: [(file, longest side px)], crop: fn(img) -> box or None.

    Returns (is_hdr, (width, height) of the first copy). EXIF and GPS are not copied; the colour profile is."""
    picture, exif, icc, data = load(path)
    orientation = exif.get(274, 1)
    box = crop(picture) if crop else None
    if box:
        picture_full_w, picture_full_h = picture.size
        picture = picture.crop(box)
    gm = find_gainmap(data) if data[:2] == b"\xff\xd8" else None
    if gm:
        gain = upright(Image.open(io.BytesIO(gm[0])), orientation)
        gain.load()
        if box:
            sx, sy = gain.width / picture_full_w, gain.height / picture_full_h
            gain = gain.crop((round(box[0] * sx), round(box[1] * sy), round(box[2] * sx), round(box[3] * sy)))
        primary = segments(data)
        iso_primary = next((p for _, m, p in primary if m == 0xE2 and p.startswith(ISO_ID)), None)
        has_version = any(m == 0xE1 and p.startswith(XMP_ID) and b"hdrgm:Version" in p for _, m, p in primary)
    first = None
    for out, max_px in outputs:
        pic = picture.copy()
        pic.thumbnail((max_px, max_px), Image.LANCZOS)
        buf = io.BytesIO()
        pic.save(buf, "JPEG", quality=quality, optimize=True, icc_profile=icc)
        jpeg = buf.getvalue()
        if gm:
            g = gain.resize((max(1, round(pic.width * gain.width / picture.width)),
                             max(1, round(pic.height * gain.height / picture.height))), Image.LANCZOS)
            gbuf = io.BytesIO()
            g.save(gbuf, "JPEG", quality=88)
            gjpeg = gbuf.getvalue()
            gjpeg = gjpeg[:2] + b"".join(segment(m, p) for m, p in gm[1]) + gjpeg[2:]
            # keep the JFIF header first, then the HDR blocks and the MPF index
            at = 2
            first_seg = segments(jpeg)[0] if segments(jpeg) else None
            if first_seg and first_seg[1] == 0xE0:
                at = first_seg[0] + 4 + len(first_seg[2])
            head = (segment(0xE1, PRIMARY_XMP) if has_version else b"") + (segment(0xE2, iso_primary) if iso_primary else b"")
            primary_len = len(jpeg) + len(head) + MPF_SEGMENT_LEN
            index_pos = at + len(head) + 8          # where the MPF byte-order mark sits
            mpf = mpf_segment(primary_len, len(gjpeg), primary_len - index_pos, gm[2])
            jpeg = jpeg[:at] + head + mpf + jpeg[at:] + gjpeg
        with open(out, "wb") as f:
            f.write(jpeg)
        first = first or pic.size
    # HDR either through a gain map, or because the picture itself is encoded in PQ/HLG (its colour profile says so)
    return bool(gm) or icc_is_hdr(icc), first


def icc_is_hdr(icc):
    """True when an ICC profile describes PQ or HLG (HDR) encoding, read from its cicp tag or description."""
    if not icc or len(icc) < 132:
        return False
    for k in range(struct.unpack(">I", icc[128:132])[0]):
        sig, off, size = struct.unpack(">4sII", icc[132 + 12 * k:144 + 12 * k])
        tag = icc[off:off + size]
        if sig == b"cicp" and len(tag) >= 12:
            return tag[9] in (16, 18)          # transfer characteristics: 16 = PQ, 18 = HLG
        if sig == b"desc":
            text = tag.replace(b"\x00", b"")
            if any(k in text for k in (b" PQ", b"PQ ", b"HLG", b"2100")):
                return True
    return False
