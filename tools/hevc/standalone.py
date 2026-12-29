#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Rebuild the r10 service from a small subset of the pinned Android checkout."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

import build_service as service

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / 'tools'
sys.path.insert(0, str(TOOLS))
from prepare_platform import hevc_port, sha256

CLANG = 'prebuilts/clang/host/linux-x86'
PROJECTS = (
    CLANG, service.PROJECT, 'bionic', 'external/ffmpeg', 'external/fmtlib', 'external/libdrm',
    'external/minigbm', 'frameworks/av', 'frameworks/native', 'hardware/interfaces',
    'hardware/intel/common/libva', 'hardware/libhardware', 'system/core', 'system/libbase',
    'system/libfmq', 'system/libhidl', 'system/libhwbinder', 'system/logging', 'system/tools/hidl',
)
AIDL_SHA = '18b31f1ab7ebbcde3e67a4eb47ce6bd58f35ae179f9227a23d2785e37e5ec00b'
BUFFER_SHA = '287035e1d41954725d17f0729fa6c163dac80e0cd8980653720366dc2a9b71e9'
# Match the compiler and Android platform libc++ ABI in the product configuration.
CLANG_FILES = re.compile(
    r'clang-r547379/(?:bin/(?:clang-20|ld\.lld|lld)|include/c\+\+/.*|android_libc\+\+/platform/x86_64/.*|'
    r'lib/clang/20/(?:include/.*|lib/linux/libclang_rt.builtins-x86_64-android\.a))')


def verify(path: Path, expected: str) -> None:
    if sha256(path) != expected:
        raise ValueError(f'Unexpected SHA-256 for {path}')


def run(*cmd, **kwargs):
    return subprocess.run(cmd, check=True, **kwargs)


def output(*cmd) -> str:
    return subprocess.check_output(cmd, text=True)


def fetch(work: Path) -> None:
    manifest = ROOT / 'platform/manifest.xml'
    lock = json.loads((ROOT / 'platform/input-lock.json').read_text())
    verify(manifest, lock['manifest_sha256'])
    tree = ET.parse(manifest)
    remotes = {r.get('name'): r.get('fetch').rstrip('/') for r in tree.findall('remote')}
    remotes['github'] = 'https://github.com'
    projects = {p.get('path', p.get('name')): p for p in tree.findall('project')}

    def checkout(name: str) -> None:
        p = projects[name]
        remote = remotes[p.get('remote', 'github')]
        if not remote.startswith(('https://github.com', 'https://android.googlesource.com')):
            raise ValueError(f'Unexpected source host for {name}')
        revision = p.get('revision')
        target = work / 'src' / name
        target.mkdir(parents=True)
        git = ['git', '-C', target, '-c', 'http.version=HTTP/1.1']
        run(*git, 'init', '-q')
        run(*git, 'remote', 'add', 'origin', remote + '/' + p.get('name'))
        args = ['fetch', '-q', '--depth=1', '--no-tags']
        if name == CLANG:
            # Fetch just the blobs used below instead of the full multi-version toolchain.
            run(*git, 'config', 'remote.origin.promisor', 'true')
            run(*git, 'config', 'remote.origin.partialCloneFilter', 'blob:none')
            run(*git, *args, '--filter=blob:none', 'origin', revision)
            files = {}
            for entry in output(*git, 'ls-tree', '-r', revision, 'clang-r547379').splitlines():
                meta, path = entry.split('\t', 1)
                if CLANG_FILES.fullmatch(path):
                    files[path] = meta.split()[2]
            if 'clang-r547379/bin/clang-20' not in files:
                raise ValueError('Missing pinned Clang')
            run(*git, 'fetch', '-q', '--no-tags', '--no-write-fetch-head', '--filter=blob:none',
                '--stdin', 'origin', input='\n'.join(sorted(set(files.values()))) + '\n', text=True)
            run(*git, 'checkout', '-q', revision, '--', *files)
        else:
            run(*git, *args, 'origin', revision)
            run(*git, 'checkout', '-q', '--detach', revision)
        print(f'Checked out {name} at {revision[:10]}', flush=True)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(checkout, PROJECTS))

    aidl = work / 'gen/aidl-in/android/hardware/HardwareBuffer.aidl'
    aidl.parent.mkdir(parents=True)
    base = projects['frameworks/base']
    url = (f'https://raw.githubusercontent.com/los-tv-x86/{base.get("name")}/{base.get("revision")}'
           '/core/java/android/hardware/HardwareBuffer.aidl')
    run('curl', '-fsSL', '--retry', '2', '--output', aidl, url)
    verify(aidl, BUFFER_SHA)

    codec = work / 'src' / service.PROJECT
    ports = [p for p in lock['source_ports'] if p['repository'] == service.PROJECT]
    for port in [*ports, hevc_port(lock['source_ports'], ROOT)]:
        path = ROOT / port['patch']
        verify(path, port['sha256'])
        run('git', '-C', codec, 'apply', path)
    service.check_source(work / 'src')


def needed(report: str) -> list[str]:
    return re.findall(r'\(NEEDED\).*?\[([a-zA-Z0-9._+@-]+)\]', report)


def extract(work: Path, iso: Path) -> None:
    """Read the verified r9 filesystem without mounting it or running Android binaries."""
    record = json.loads((ROOT / 'releases/r9-image-verification.json').read_text())
    verify(iso, record['files']['StremioBox-Android16-r9-nuc10_tv.iso']['sha256'])
    link = work / 'link'
    link.mkdir()
    with tempfile.TemporaryDirectory(dir=work) as folder:
        outer = Path(folder) / 'system.efs'
        container = Path(folder) / 'unpacked'
        run('xorriso', '-osirrox', 'on', '-indev', iso, '-extract', '/system.efs', outer)
        verify(outer, record['files']['system.efs']['sha256'])
        run('fsck.erofs', '--extract=' + str(container), outer, stdout=subprocess.DEVNULL)
        inner = container / 'system.img'
        verify(inner, record['packaged_metadata']['inner_system_image_sha256'])

        def dump(src: str, dest: str) -> None:
            run('debugfs', '-R', f'dump /{src} {dest}', inner, cwd=link, stderr=subprocess.PIPE)
            if not (link / dest).is_file() or (link / dest).read_bytes()[:4] != b'\x7fELF':
                raise ValueError(f'Could not extract {src}')

        dump(service.TARGET, 'r9')
        verify(link / 'r9', service.R9_SHA256)
        libs = needed(output('readelf', '-Wd', link / 'r9'))
        if len(libs) != 25:
            raise ValueError('Unexpected r9 dependency count')
        for lib in libs:
            directory = 'lib64/bootstrap' if lib in ('libm.so', 'libdl.so', 'libc.so') else 'vendor/lib64'
            if lib in ('liblog.so', 'libbinder_ndk.so'):
                directory = 'lib64'
            dump(f'system/{directory}/{lib}', lib)
        (link / 'needed').write_text('\n'.join(libs) + '\n')


def validate(work: Path) -> None:
    binary = work / 'obj' / service.MODULE
    original = work / 'link/r9'
    report = output('readelf', '-Wld', binary)
    spec = service.changes(binary.read_bytes(), report)
    if needed(report) != needed(output('readelf', '-Wd', original)):
        raise ValueError('The shared library list differs from r9')

    def imports(path):
        symbols = output('readelf', '-W', '--dyn-syms', path)
        return sorted(re.findall(r'\bUND +(\S+)', symbols))

    def codecs(path):
        return sorted(re.findall(rb'c2\.ffmpeg\.[a-z0-9]+\.decoder\0', path.read_bytes()))

    if imports(original) != imports(binary) or codecs(original) != codecs(binary):
        raise ValueError('Unexpected change in required symbols or decoder registration')
    expected = json.loads((ROOT / 'releases/r10-changes.json').read_text())
    if spec['changes'] != [c for c in expected['changes'] if c['path'] == service.TARGET]:
        raise ValueError('The compiled binary differs from the published r10 input')
    stage = work / 'stage'
    stage.mkdir()
    shutil.copyfile(binary, stage / service.MODULE)
    (stage / 'changes.json').write_text(json.dumps(spec, indent=2) + '\n')
    print(f'Verified r10 service and staged files in {stage}')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, required=True, help='New directory on a Linux filesystem')
    parser.add_argument('--base-iso', type=Path, required=True)
    parser.add_argument('--aidl', type=Path, required=True, help='Android SDK 36.0.0 build-tools/aidl')
    parser.add_argument('--host-root', type=Path, default=Path('/'), help='Root of Ubuntu host packages')
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ('Linux', 'x86_64'):
        raise OSError('Use Linux x86_64')
    work = args.work.absolute()
    if any(c.isspace() for c in str(work) + str(args.host_root)):
        raise ValueError('Choose work and host package directories without spaces for GNU make')
    verify(args.aidl, AIDL_SHA)
    work.mkdir(parents=True)
    fetch(work)
    extract(work, args.base_iso.resolve())
    run('bash', TOOLS / 'hevc/standalone.sh', args.aidl.resolve(), args.host_root.resolve(), cwd=work)
    service.check_source(work / 'src')
    validate(work)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f'r10 service build failed: {error}')
