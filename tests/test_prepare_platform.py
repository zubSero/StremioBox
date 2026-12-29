# SPDX-License-Identifier: MIT
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import prepare_platform


def run(directory, *args):
    return subprocess.check_output(['git', '-C', str(directory), *args], text=True).strip()


class PreparationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.source = root / 'source'
        self.public = root / 'public'
        (self.source / 'build').mkdir(parents=True)
        (self.source / 'build/envsetup.sh').write_text('# fixture')
        self.project = self.source / 'frameworks/example'
        self.project.mkdir(parents=True)
        run(self.project, 'init', '-q')
        run(self.project, 'config', 'user.name', 'Fixture')
        run(self.project, 'config', 'user.email', 'fixture@example.invalid')
        run(self.project, 'config', 'core.autocrlf', 'false')
        self.file = self.project / 'value.txt'
        self.file.write_bytes(b'before\n')
        run(self.project, 'add', '.')
        run(self.project, 'commit', '-qm', 'Fixture source')
        revision = run(self.project, 'rev-parse', 'HEAD')
        self.file.write_bytes(b'after\n')
        patch = run(self.project, 'diff') + '\n'
        run(self.project, 'checkout', '--', 'value.txt')
        (self.public / 'platform/patches').mkdir(parents=True)
        (self.public / 'platform/product/stremiobox').mkdir(parents=True)
        (self.public / 'platform/product/example.mk').write_text('# fixture product')
        patch_path = self.public / 'platform/patches/0001.patch'
        patch_path.write_bytes(patch.encode())
        manifest = f'<manifest><project name="example" path="frameworks/example" revision="{revision}"/></manifest>\n'.encode()
        (self.public / 'platform/manifest.xml').write_bytes(manifest)
        self.lock = {'manifest_project_count': 1, 'manifest_sha256': hashlib.sha256(manifest).hexdigest(),
                     'source_ports': [{'repository': 'frameworks/example', 'patch': 'platform/patches/0001.patch',
                                       'sha256': hashlib.sha256(patch.encode()).hexdigest()}]}
        self.save_lock()
        self.apk = root / 'input.apk'
        self.apk.write_bytes(b'fixture app')
        self.app_hash = hashlib.sha256(self.apk.read_bytes()).hexdigest()
        self.destination = self.source / 'device/local/nuc10_tv'

    def save_lock(self):
        (self.public / 'platform/input-lock.json').write_text(json.dumps(self.lock), encoding='utf-8')

    def prepare(self, apply=False):
        prepare_platform.prepare(self.source, self.apk, apply, self.public, self.app_hash)

    def test_preview_does_not_change_checkout(self):
        self.prepare()
        self.assertEqual(self.file.read_bytes(), b'before\n')
        self.assertFalse(self.destination.exists())
        self.assertEqual(run(self.project, 'status', '--porcelain'), '')

    def test_apply_patches_and_copies_only_into_new_product(self):
        self.prepare(apply=True)
        self.assertEqual(self.file.read_bytes(), b'after\n')
        self.assertEqual((self.destination / 'stremiobox/stremio.apk').read_bytes(), b'fixture app')
        self.assertTrue((self.destination / 'example.mk').is_file())

    def test_failure_rolls_back_previous_patch(self):
        bad = self.public / 'platform/patches/0002.patch'
        bad.write_bytes(b'diff --git a/value.txt b/value.txt\n--- a/value.txt\n+++ b/value.txt\n@@ -1 +1 @@\n-not present\n+bad\n')
        self.lock['source_ports'].append({'repository': 'frameworks/example', 'patch': 'platform/patches/0002.patch',
                                         'sha256': hashlib.sha256(bad.read_bytes()).hexdigest()})
        self.save_lock()
        with self.assertRaises(subprocess.CalledProcessError):
            self.prepare(apply=True)
        self.assertEqual(self.file.read_bytes(), b'before\n')
        self.assertEqual(run(self.project, 'status', '--porcelain'), '')
        self.assertFalse(self.destination.exists())
        self.assertEqual(list(self.destination.parent.glob('.stremiobox-*')), [])

    def test_dirty_checkout_is_preserved_and_rejected(self):
        self.file.write_bytes(b'my local changes\n')
        with self.assertRaises(ValueError):
            self.prepare(apply=True)
        self.assertEqual(self.file.read_bytes(), b'my local changes\n')
        self.assertFalse(self.destination.exists())

    def test_existing_product_is_preserved(self):
        self.destination.mkdir(parents=True)
        existing = self.destination / 'keep.txt'
        existing.write_text('keep')
        with self.assertRaises(FileExistsError):
            self.prepare(apply=True)
        self.assertEqual(existing.read_text(), 'keep')
        self.assertEqual(self.file.read_bytes(), b'before\n')

    def test_wrong_app_or_patch_is_rejected_before_mutation(self):
        self.apk.write_bytes(b'wrong app')
        with self.assertRaises(ValueError):
            self.prepare(apply=True)
        self.assertEqual(self.file.read_bytes(), b'before\n')
        self.apk.write_bytes(b'fixture app')
        (self.public / self.lock['source_ports'][0]['patch']).write_bytes(b'changed patch')
        with self.assertRaises(ValueError):
            self.prepare(apply=True)
        self.assertFalse(self.destination.exists())

    def test_new_project_revision_is_rejected(self):
        self.file.write_bytes(b'new source\n')
        run(self.project, 'add', '.')
        run(self.project, 'commit', '-qm', 'A different source revision')
        with self.assertRaises(ValueError):
            self.prepare(apply=True)
        self.assertFalse(self.destination.exists())

    def hevc_fixture(self):
        # A two-port project exercises the regular rollback path for a third port.
        original = self.lock['source_ports'][0]
        second = self.public / 'platform/patches/0016.patch'
        second.write_bytes(b'--- a/value.txt\n+++ b/value.txt\n@@ -1 +1 @@\n-after\n+base\n')
        self.lock['source_ports'].append({
            'repository': original['repository'], 'patch': second.relative_to(self.public).as_posix(),
            'sha256': prepare_platform.sha256(second)})
        self.save_lock()
        fix = self.public / prepare_platform.HEVC_PATCH
        fix.parent.mkdir()
        fix.write_bytes(b'--- a/value.txt\n+++ b/value.txt\n@@ -1 +1 @@\n-base\n+hevc\n')
        patcher = mock.patch.multiple(
            prepare_platform, HEVC_PROJECT=original['repository'],
            HEVC_BASE=tuple(port['patch'] for port in self.lock['source_ports']),
            HEVC_SHA256=prepare_platform.sha256(fix))
        patcher.start()
        self.addCleanup(patcher.stop)
        return fix

    def prepare_hevc(self, apply=True):
        prepare_platform.prepare(self.source, self.apk, apply, self.public, self.app_hash,
                                 hevc_input_buffer=True)

    def test_hevc_opt_in_is_independent_of_stores(self):
        self.hevc_fixture()
        saved = (self.public / 'platform/input-lock.json').read_bytes()
        self.prepare_hevc(apply=False)
        self.assertEqual(self.file.read_bytes(), b'before\n')
        self.assertFalse(self.destination.exists())
        self.prepare_hevc()
        self.assertEqual(self.file.read_bytes(), b'hevc\n')
        self.assertEqual((self.public / 'platform/input-lock.json').read_bytes(), saved)
        self.assertFalse((self.destination / 'stremiobox/store-assets').exists())

    def test_default_does_not_apply_hevc(self):
        self.hevc_fixture()
        self.prepare(apply=True)
        self.assertEqual(self.file.read_bytes(), b'base\n')

    def test_hevc_bad_patch_or_reordered_base_leaves_checkout_clean(self):
        fix = self.hevc_fixture()
        self.lock['source_ports'].reverse()
        self.save_lock()
        with self.assertRaisesRegex(ValueError, 'in order'):
            self.prepare_hevc()
        self.lock['source_ports'].reverse()
        self.save_lock()
        fix.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            self.prepare_hevc()
        self.assertEqual(run(self.project, 'status', '--porcelain'), '')
        self.assertFalse(self.destination.exists())

    def test_hevc_conflict_rolls_back_both_prior_patches(self):
        fix = self.hevc_fixture()
        fix.write_bytes(fix.read_bytes().replace(b'-base', b'-conflict'))
        with mock.patch.object(prepare_platform, 'HEVC_SHA256', prepare_platform.sha256(fix)):
            with self.assertRaises(subprocess.CalledProcessError):
                self.prepare_hevc()
        self.assertEqual(self.file.read_bytes(), b'before\n')
        self.assertEqual(run(self.project, 'status', '--porcelain'), '')
        self.assertFalse(self.destination.exists())

    def candidate_fixture(self):
        candidate_dir = self.public / 'platform/next'
        candidate_dir.mkdir()
        followup = candidate_dir / 'console.patch'
        followup.write_bytes(b'diff --git a/value.txt b/value.txt\n--- a/value.txt\n+++ b/value.txt\n@@ -1 +1 @@\n-after\n+candidate\n')
        product = self.public / 'platform/product/stremiobox'
        (product / 'firstboot.sh').write_bytes(b'original seed\n')
        product_patch = candidate_dir / 'stores.patch'
        product_patch.write_bytes(b'diff --git a/firstboot.sh b/firstboot.sh\n--- a/firstboot.sh\n+++ b/firstboot.sh\n@@ -1 +1 @@\n-original seed\n+store seed\n')
        self.store_dir = self.public.parent / 'store-apks'
        self.store_dir.mkdir()
        self.store = self.store_dir / 'Store.apk'
        self.store.write_bytes(b'signed fixture store')
        self.candidate = {
            'base_input_lock_sha256': prepare_platform.sha256(self.public / 'platform/input-lock.json'),
            'after_patch': 'platform/patches/0001.patch',
            'source_port': {'repository': 'frameworks/example', 'patch': 'platform/next/console.patch',
                            'sha256': prepare_platform.sha256(followup)},
            'product_patch': {'directory': 'stremiobox', 'patch': 'platform/next/stores.patch',
                              'sha256': prepare_platform.sha256(product_patch)},
            'stores': [{'file': self.store.name, 'bytes': self.store.stat().st_size,
                        'sha256': prepare_platform.sha256(self.store)}],
        }
        (candidate_dir / 'inputs.json').write_text(json.dumps(self.candidate), encoding='utf-8')

    def prepare_candidate(self):
        prepare_platform.prepare(self.source, self.apk, True, self.public, self.app_hash,
                                 next_release=True, store_apks=self.store_dir)

    def test_candidate_applies_after_base_and_preserves_published_inputs(self):
        self.candidate_fixture()
        base_lock = (self.public / 'platform/input-lock.json').read_bytes()
        self.prepare_candidate()
        self.assertEqual(self.file.read_bytes(), b'candidate\n')
        self.assertEqual((self.destination / 'stremiobox/firstboot.sh').read_bytes(), b'store seed\n')
        self.assertEqual((self.destination / 'stremiobox/store-assets/Store.apk').read_bytes(), b'signed fixture store')
        self.assertEqual((self.public / 'platform/product/stremiobox/firstboot.sh').read_bytes(), b'original seed\n')
        self.assertEqual((self.public / 'platform/input-lock.json').read_bytes(), base_lock)

    def test_candidate_rejects_corrupt_store_before_source_changes(self):
        self.candidate_fixture()
        self.store.write_bytes(b'corrupt input')
        with self.assertRaises(ValueError):
            self.prepare_candidate()
        self.assertEqual(self.file.read_bytes(), b'before\n')
        self.assertFalse(self.destination.exists())

    def test_candidate_conflict_rolls_back_base_patch(self):
        self.candidate_fixture()
        patch = self.public / self.candidate['source_port']['patch']
        patch.write_bytes(patch.read_bytes().replace(b'-after', b'-conflict'))
        self.candidate['source_port']['sha256'] = prepare_platform.sha256(patch)
        (self.public / 'platform/next/inputs.json').write_text(json.dumps(self.candidate), encoding='utf-8')
        with self.assertRaises(subprocess.CalledProcessError):
            self.prepare_candidate()
        self.assertEqual(self.file.read_bytes(), b'before\n')
        self.assertEqual(run(self.project, 'status', '--porcelain'), '')
        self.assertFalse(self.destination.exists())


if __name__ == '__main__':
    unittest.main()
