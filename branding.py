"""Petit logo PNG normalisé, sans dépendance graphique dans le service central."""
import base64
import binascii
import struct
import zlib

MAX_LOGO_BYTES = 1024 * 1024
MAX_LOGO_WIDTH, MAX_LOGO_HEIGHT = 2048, 1024


def decode_logo(content):
    from core import Error
    try:
        if not isinstance(content, str) or len(content) > (MAX_LOGO_BYTES + 2) // 3 * 4:
            raise ValueError
        raw = base64.b64decode(content, validate=True)
        if not raw or len(raw) > MAX_LOGO_BYTES or raw[:8] != b'\x89PNG\r\n\x1a\n':
            raise ValueError
        position, payload, header, ended = 8, bytearray(), None, False
        while position < len(raw):
            length, = struct.unpack_from('>I', raw, position)
            tag = raw[position + 4:position + 8]
            end = position + 12 + length
            if end > len(raw):
                raise ValueError
            body = raw[position + 8:end - 4]
            crc, = struct.unpack_from('>I', raw, end - 4)
            if binascii.crc32(tag + body) & 0xffffffff != crc:
                raise ValueError
            if header is None:
                if tag != b'IHDR' or length != 13:
                    raise ValueError
                header = struct.unpack('>IIBBBBB', body)
                width, height, depth, color, compression, filtering, interlace = header
                if not (0 < width <= MAX_LOGO_WIDTH and 0 < height <= MAX_LOGO_HEIGHT
                        and depth == 8 and color in (2, 6) and compression == filtering == interlace == 0):
                    raise ValueError
            elif tag == b'IHDR':
                raise ValueError
            if tag == b'IDAT':
                payload.extend(body)
            if tag == b'IEND':
                if length or end != len(raw):
                    raise ValueError
                ended = True
                break
            position = end
        if not ended or not payload:
            raise ValueError
        expected = height * (1 + width * (4 if color == 6 else 3))
        inflater = zlib.decompressobj()
        pixels = inflater.decompress(payload, expected + 1)
        if len(pixels) != expected or not inflater.eof or inflater.unused_data or inflater.unconsumed_tail:
            raise ValueError
        stride = expected // height
        if any(pixels[y * stride] > 4 for y in range(height)):
            raise ValueError
        return raw
    except (ValueError, TypeError, binascii.Error, struct.error, zlib.error):
        raise Error('Logo invalide. Importez une image PNG ou JPEG depuis l’administration (1 Mo maximum après conversion).')
