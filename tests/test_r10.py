# SPDX-License-Identifier: MIT
"""Cross-check released files against the actual boot and hardware records."""
import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def record(name):
    return json.loads((ROOT / 'releases' / (name + '.json')).read_text(encoding='utf-8'))


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.spec = record('r10-changes')
        self.boot = record('r10-boot-validation')
        self.manifest = record('r10')
        self.hardware = record('r10-hardware-validation')
        self.inputs = {item['input']: item for item in self.spec['changes']}

    def test_six_inputs_match_booted_image(self):
        sources = {
            'StremioBoxHome-1.2.apk': 'home/StremioBoxHome-1.2.apk',
            'nuc-nuvio-hdr': 'nuvio-hdr/install-nuvio-hdr.sh',
            'nuc-media-watch': 'power-idle/nuc-media-watch.sh',
            'nuc-idle-watch': 'power-idle/nuc-idle-watch.sh',
        }
        self.assertEqual(len(self.spec['changes']), 6)
        self.assertEqual(set(self.inputs), set(sources) | {
            'libplayer-hdr12.so', 'android.hardware.media.c2-ffmpeg-service'})
        for name, path in sources.items():
            body = (ROOT / 'platform/next' / path).read_bytes()
            self.assertEqual(hashlib.sha256(body).hexdigest(), self.inputs[name]['sha256'])
        for item in self.inputs.values():
            path = ('/' + item['path']).replace('/system/vendor/', '/vendor/')
            self.assertEqual(self.boot['system_files_sha256'][path], item['sha256'])
        self.assertEqual(self.boot['iso_sha256'], self.manifest['image']['sha256'])
        self.assertEqual(record('r10-image-verification')['base_iso_sha256'], record('r9')['image']['sha256'])

    def test_launcher_and_optional_adapter(self):
        home = self.manifest['home']
        self.assertEqual(home, self.spec['home'])
        self.assertEqual(home, record('r10-image-verification')['home'])
        self.assertEqual(home['version'], self.boot['home_version'])
        self.assertEqual(home['sha256'], self.inputs['StremioBoxHome-1.2.apk']['sha256'])
        adapter = self.boot['optional_nuvio_guest']
        installer = (ROOT / 'platform/next/nuvio-hdr/install-nuvio-hdr.sh').read_text(encoding='utf-8')
        self.assertTrue(adapter['automatic_attachment'])
        self.assertEqual(adapter['adapter_sha256'], self.inputs['libplayer-hdr12.so']['sha256'])
        for field in ('adapter_sha256', 'apk_sha256', 'version'):
            self.assertIn(adapter[field], installer)

    def test_rebooted_decoder_and_fragmentation_control(self):
        service = self.inputs['android.hardware.media.c2-ffmpeg-service']
        self.assertTrue(self.hardware['verified_running_service_after_reboot'])
        self.assertFalse(self.hardware['temporary_service_mount'])
        self.assertEqual(service['before'], self.hardware['service_before_sha256'])
        self.assertEqual(service['sha256'], self.hardware['service_after_sha256'])
        self.assertEqual(self.hardware['after_reboot']['capacity_checks'], self.boot['input_buffer_results'])
        for run, default in [('original', 'original'), ('after_reboot', 'patched')]:
            cases = self.hardware[run]['pattern_checks']
            self.assertEqual(len(cases), 9)
            self.assertEqual({(v['mode'], v['pattern']) for v in cases},
                             {(m, q) for m in (default, 'explicit', 'fragmented') for q in (43, 37, 33)})
            for case in cases:
                expected_broken = case['pattern'] != 43 and case['mode'] in ('original', 'fragmented')
                self.assertEqual(case['frames'], 36)
                self.assertEqual(case['striped_frames'], case['frames'] if expected_broken else 0)
                self.assertEqual(case['input_bytes'], 1048576 if case['mode'] == 'original' else 8388608)
