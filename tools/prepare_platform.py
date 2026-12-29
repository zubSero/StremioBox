#!/usr/bin/env python3
"""Validate a pinned Android checkout and optionally apply the public overlay."""
# SPDX-License-Identifier: MIT
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
APP_SHA256 = '3a9f86646ba18f4f11073dfbb01e10b1d4019e78d89ba58ec3de79f36f6cfc8c'
HEVC_PROJECT = 'external/stagefright-plugins'
HEVC_PATCH = 'platform/next/0024-codec-hevc-input-size.patch'
HEVC_SHA256 = '35dfa8ec9af657a715e725ecaec9a0389e7c3b38e4191108602cc8571cec04f2'
HEVC_BASE = ('platform/patches/0002-codec-native-p010.patch',
             'platform/patches/0016-codec-ahwb-buffer-identity.patch')


def sha256(path: Path) -> str:
    checksum = hashlib.sha256()
    with path.open('rb') as src:
        for data in iter(lambda: src.read(4 * 1024 * 1024), b''):
            checksum.update(data)
    return checksum.hexdigest()


def git(directory: Path, *args: str) -> str:
    return subprocess.check_output(['git', '-C', str(directory), *args], text=True).strip()


def within(root: Path, relative: str) -> Path:
    target = (root / relative).resolve()
    if not target.is_relative_to(root.resolve()) or target == root.resolve():
        raise ValueError(f'Unsafe relative path: {relative}')
    return target


def hevc_port(ports: list[dict], public_root: Path = ROOT) -> dict:
    """Keep 0024 independent of the store candidate and the published input lock."""
    base = tuple(p['patch'] for p in ports if p['repository'] == HEVC_PROJECT)
    if base != HEVC_BASE:
        raise ValueError('HEVC candidate requires the original 0002 and 0016 codec ports in order')
    if sha256(within(public_root, HEVC_PATCH)) != HEVC_SHA256:
        raise ValueError('HEVC candidate patch checksum mismatch')
    return {'repository': HEVC_PROJECT, 'patch': HEVC_PATCH, 'sha256': HEVC_SHA256}


def prepare(source: Path, apk: Path, apply: bool = False, public_root: Path = ROOT,
            expected_app_hash: str = APP_SHA256, *, next_release: bool = False,
            store_apks: Path | None = None, hevc_input_buffer: bool = False) -> None:
    source = source.resolve()
    if not (source / 'build/envsetup.sh').is_file():
        raise ValueError('Source is not an Android checkout with build/envsetup.sh')
    lock = json.loads((public_root / 'platform/input-lock.json').read_text(encoding='utf-8'))
    ports = list(lock['source_ports'])
    candidate = None
    store_inputs = []
    if next_release:
        candidate = json.loads((public_root / 'platform/next/inputs.json').read_text(encoding='utf-8'))
        if sha256(public_root / 'platform/input-lock.json') != candidate['base_input_lock_sha256']:
            raise ValueError('Next-release candidate does not match the published base lock')
        after = next(i for i, port in enumerate(ports) if port['patch'] == candidate['after_patch'])
        ports.insert(after + 1, candidate['source_port'])
        product_patch = within(public_root, candidate['product_patch']['patch'])
        if sha256(product_patch) != candidate['product_patch']['sha256']:
            raise ValueError('Next-release product patch checksum mismatch')
        if store_apks is None:
            raise ValueError('--next-release requires --store-apks with the pinned store APKs')
        for spec in candidate['stores']:
            path = within(store_apks, spec['file'])
            if not path.is_file() or path.stat().st_size != spec['bytes'] or sha256(path) != spec['sha256']:
                raise ValueError(f'Store APK input mismatch: {spec["file"]}')
            store_inputs.append((path, spec))
    elif store_apks is not None:
        raise ValueError('--store-apks requires --next-release')
    if hevc_input_buffer:
        ports.append(hevc_port(ports, public_root))
    manifest_path = public_root / 'platform/manifest.xml'
    if sha256(manifest_path) != lock['manifest_sha256']:
        raise ValueError('Pinned manifest hash mismatch')
    projects = ET.fromstring(manifest_path.read_bytes()).findall('project')
    if len(projects) != lock['manifest_project_count']:
        raise ValueError('Pinned manifest project count mismatch')
    revisions = {}
    for project in projects:
        path = project.get('path') or project.get('name')
        if not path or path in revisions:
            raise ValueError('Manifest has an invalid or duplicate project path')
        revisions[path] = project.get('revision')
        directory = within(source, path)
        if not directory.is_dir() or git(directory, 'rev-parse', 'HEAD') != revisions[path]:
            raise ValueError(f'Project revision mismatch: {path}')
    if not apk.is_file() or sha256(apk) != expected_app_hash:
        raise ValueError('Stremio APK does not match the original signed app input')
    destination = within(source, 'device/local/nuc10_tv')
    if destination.exists() or destination.is_symlink():
        raise FileExistsError('Product destination already exists; use a fresh locked checkout')
    steps = []
    checked = set()
    for port in ports:
        if port['repository'] not in revisions:
            raise ValueError('Patch project is absent from the locked manifest')
        directory = within(source, port['repository'])
        patch = within(public_root, port['patch'])
        if sha256(patch) != port['sha256']:
            raise ValueError(f'Patch checksum mismatch: {patch.name}')
        if directory not in checked:
            if git(directory, 'status', '--porcelain', '--untracked-files=all'):
                raise ValueError(f'Patch project has local changes: {port["repository"]}')
            checked.add(directory)
        steps.append((directory, patch))
        print(f'{"Apply" if apply else "Plan"}: {patch.name} -> {port["repository"]}', flush=True)
    if not apply:
        print('Pinned revisions, hashes and app input verified. Use --apply to prepare this checkout.')
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    applied = []
    try:
        with tempfile.TemporaryDirectory(prefix='.stremiobox-', dir=destination.parent) as staging:
            product = Path(staging) / 'product'
            shutil.copytree(public_root / 'platform/product', product)
            shutil.copyfile(apk, product / 'stremiobox/stremio.apk')
            if sha256(product / 'stremiobox/stremio.apk') != expected_app_hash:
                raise ValueError('App input changed during preparation')
            if candidate:
                overlay_dir = within(product, candidate['product_patch']['directory'])
                subprocess.run(['git', '-c', 'core.autocrlf=false', '-C', str(overlay_dir),
                                'apply', '--check', str(product_patch)], check=True)
                subprocess.run(['git', '-c', 'core.autocrlf=false', '-C', str(overlay_dir),
                                'apply', str(product_patch)], check=True)
                assets = overlay_dir / 'store-assets'
                assets.mkdir()
                for path, spec in store_inputs:
                    target = within(assets, spec['file'])
                    shutil.copyfile(path, target)
                    if target.stat().st_size != spec['bytes'] or sha256(target) != spec['sha256']:
                        raise ValueError('Store APK input changed during preparation')
            for directory, patch in steps:
                subprocess.run(['git', '-C', str(directory), 'apply', '--check', str(patch)], check=True)
                subprocess.run(['git', '-C', str(directory), 'apply', str(patch)], check=True)
                applied.append((directory, patch))
            if destination.exists() or destination.is_symlink():
                raise FileExistsError('Product destination appeared during preparation')
            os.rename(product, destination)
    except BaseException:
        for directory, patch in reversed(applied):
            subprocess.run(['git', '-C', str(directory), 'apply', '-R', str(patch)], check=True)
        raise
    print('Overlay prepared. No build, host package installation or device writes performed.')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--stremio-apk', required=True, type=Path)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--hevc-input-buffer', action='store_true',
                        help='Include the HEVC-only 8 MiB input buffer candidate (0024)')
    parser.add_argument('--next-release', action='store_true', help='Include the unpublished standby/store candidate')
    parser.add_argument('--store-apks', type=Path, help='Directory containing pinned Flicky.apk and AuroraStore.apk')
    args = parser.parse_args()
    try:
        prepare(args.source, args.stremio_apk, args.apply,
                next_release=args.next_release, store_apks=args.store_apks,
                hevc_input_buffer=args.hevc_input_buffer)
    except (OSError, ValueError, KeyError, StopIteration, subprocess.CalledProcessError) as error:
        print(f'Preparation failed: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
