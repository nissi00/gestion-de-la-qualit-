"""Lecture des pièces jointes virtuelles avec les formes de MIME documentées par Qt."""

import struct
import unittest

from windows_dragdrop import extract_virtual_files, has_virtual_files


PREFIX = 'application/x-qt-windows-mime;value='
CONTENTS = PREFIX + '"FileContents"'
DESCRIPTOR = PREFIX + '"FileGroupDescriptorW"'


def descriptor(*files):
    raw = bytearray(struct.pack('<I', len(files)))
    for name, content in files:
        entry = bytearray(592)
        struct.pack_into('<I', entry, 0, 0x40)
        struct.pack_into('<I', entry, 68, len(content))
        encoded = name.encode('utf-16-le')
        entry[72:72 + len(encoded)] = encoded
        raw.extend(entry)
    return bytes(raw)


class DropMime:
    def __init__(self, advertised, data):
        self.advertised = advertised
        self.payloads = data

    def formats(self):
        return self.advertised

    def data(self, mime_type):
        return self.payloads.get(mime_type, b'')


class WindowsAttachmentTest(unittest.TestCase):
    def test_single_photo_with_index_only_available_on_request(self):
        photo = ('Pièce jointe.jpg', b'photo')
        mime = DropMime([DESCRIPTOR, CONTENTS], {
            DESCRIPTOR: descriptor(photo), CONTENTS + ';index=0': photo[1],
        })
        self.assertTrue(has_virtual_files(mime))
        self.assertEqual(extract_virtual_files(mime), [photo])

    def test_multiple_photos_with_one_advertised_content_format(self):
        photos = [('photo-01.jpg', b'photo1'), ('photo-02.png', b'photo2')]
        mime = DropMime([DESCRIPTOR, CONTENTS], {
            DESCRIPTOR: descriptor(*photos),
            CONTENTS + ';index=0': photos[0][1],
            CONTENTS + ';index=1': photos[1][1],
        })
        self.assertEqual(extract_virtual_files(mime), photos)

    def test_single_photo_with_unindexed_content(self):
        photo = ('photo.png', b'png')
        mime = DropMime([DESCRIPTOR, CONTENTS], {DESCRIPTOR: descriptor(photo), CONTENTS: photo[1]})
        self.assertEqual(extract_virtual_files(mime), [photo])

    def test_incomplete_content_is_rejected(self):
        content = CONTENTS + ';index=0'
        mime = DropMime([DESCRIPTOR, content], {
            DESCRIPTOR: descriptor(('photo.jpg', b'photo')), content: b'ph',
        })
        with self.assertRaisesRegex(ValueError, 'absent ou incomplet'):
            extract_virtual_files(mime)
