# SPDX-License-Identifier: MIT
"""Checks for staging the Android HEVC service and preparing the offscreen test."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools' / 'hevc'))
import build_service as candidate
import prepare_check as pattern


class ServiceTests(unittest.TestCase):
    def test_digest_covers_codec_and_makefiles_only(self):
        with tempfile.TemporaryDirectory() as temp:
            tree = Path(temp)
            project = tree / candidate.PROJECT
            (project / 'codec2').mkdir(parents=True)
            for name in ['Android.mk', 'common.mk', 'codec2/Android.mk', 'codec2/video.cpp']:
                (project / name).write_bytes(name.encode())
            with patch.object(candidate, 'SOURCE_SHA256', candidate.source_digest(project)):
                (project / 'README').write_text('Unrelated')
                candidate.check_source(tree)
                (project / 'codec2/video.cpp').write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError, 'Codec sources differ'):
                    candidate.check_source(tree)

    def test_rejects_missing_build_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            tree = Path(temp)
            stage = tree / 'stage'
            with self.assertRaisesRegex(FileNotFoundError, 'build input'):
                candidate.build(tree, tree / 'out', stage)
            self.assertFalse(stage.exists())
            stage.mkdir()
            with self.assertRaises(FileExistsError):
                candidate.build(tree, tree / 'out', stage)

    def test_rejects_unmodified_or_wrong_service(self):
        old = b'unchanged binary fixture'
        with patch.object(candidate, 'R9_SHA256', hashlib.sha256(old).hexdigest()):
            with self.assertRaisesRegex(ValueError, 'original r9'):
                candidate.changes(old, '')
        with self.assertRaisesRegex(ValueError, 'x86_64'):
            candidate.changes(b'wrong input', '')

    def test_delta_is_limited_to_the_codec_service(self):
        # Exercise only the manifest writer using a small header and a readelf report.
        blob = (b'\x7fELF\x02\x01\x01' + bytes(9) + b'\x03\x00\x3e\x00'
                b'c2.ffmpeg.hevc.decoder\0')
        report = ('[Requesting program interpreter: /system/bin/linker64]\n'
                  '(NEEDED) Shared library: [libavcodec.so]\n'
                  '(NEEDED) Shared library: [libcodec2_vndk.so]\n'
                  '(NEEDED) Shared library: [libva.so]\n')
        spec = candidate.changes(blob, report)
        self.assertEqual((spec['base_revision'], spec['revision']), (9, 10))
        change, = spec['changes']
        self.assertEqual(change['path'], 'system/vendor/bin/hw/' + candidate.MODULE)
        self.assertEqual(change['before'], candidate.R9_SHA256)
        self.assertEqual(change['sha256'], hashlib.sha256(blob).hexdigest())
        for wrong, info in ((blob, report.replace('libva.so', 'software')),
                            (blob.replace(b'\x3e', b'\xb7'), report), (blob, '')):
            with self.assertRaises(ValueError):
                candidate.changes(wrong, info)


class PatternTests(unittest.TestCase):
    def test_packet_preserves_timestamp_and_boundaries(self):
        block = b'\x81\xff\xfe\x80\0\0\0\x02\x26\x01\0\0\0\x03\x50\x01\x80'
        delta, data = pattern.packet(block)
        self.assertEqual(delta, -2)
        self.assertEqual(data, pattern.START + b'\x26\x01' + pattern.START + b'\x50\x01\x80')

    def test_rejects_incomplete_or_laced_input(self):
        for block in (b'\x81\0\0\x80\0\0\0\x08\x26', b'\x81\0\0\x82\0\0\0\x02\x26\x01'):
            with self.assertRaises(ValueError):
                pattern.packet(block)
        with self.assertRaises(ValueError):
            list(pattern.elements(b'\xa3\x86short'))
        with self.assertRaises(ValueError):
            pattern.codec_header(b'')


if __name__ == '__main__':
    unittest.main()
