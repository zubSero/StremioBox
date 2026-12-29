#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check the patched codec project, or build and stage the HEVC candidate for an r9 repack."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

MODULE = 'android.hardware.media.c2-ffmpeg-service'
TARGET = 'system/vendor/bin/hw/' + MODULE
PROJECT = 'external/stagefright-plugins'
# Android.mk, common.mk and codec2/ from ceb4d6bc with just 0002, 0016 and 0024.
SOURCE_SHA256 = '3d57fa2f06dea105b13e85392017f88dab0a1d23942c1ac9d33c00c8de4b282b'
R9_SHA256 = 'cc15b3d9cc1126ca6d68cce4d12f5c5c7ff40c39ce5ee45b8c832f2d255235a6'


def source_digest(project: Path) -> str:
    paths = [project / 'Android.mk', project / 'common.mk']
    paths.extend(p for p in (project / 'codec2').rglob('*') if p.is_file())
    checksum = hashlib.sha256()
    for path in sorted(paths, key=lambda p: p.relative_to(project).as_posix()):
        checksum.update(path.relative_to(project).as_posix().encode() + b'\0')
        checksum.update(hashlib.sha256(path.read_bytes()).digest())
    return checksum.hexdigest()


def check_source(source: Path) -> None:
    if source_digest(source / PROJECT) != SOURCE_SHA256:
        raise ValueError('Codec sources differ from the pinned HEVC candidate. Check the revision, ports and LF endings.')


def changes(binary: bytes, elf_report: str) -> dict:
    digest = hashlib.sha256(binary).hexdigest()
    if digest == R9_SHA256:
        raise ValueError('Build produced the original r9 service')
    # Reject host builds, the wrong ABI, unrelated executables and software-only variants.
    dependencies = {line.split('[', 1)[1].split(']', 1)[0] for line in elf_report.splitlines()
                    if '(NEEDED)' in line and '[' in line}
    if (binary[:7] != b'\x7fELF\x02\x01\x01' or binary[16:20] != b'\x03\x00\x3e\x00'
            or b'c2.ffmpeg.hevc.decoder\0' not in binary
            or 'program interpreter: /system/bin/linker64]' not in elf_report
            or not {'libavcodec.so', 'libcodec2_vndk.so', 'libva.so'} <= dependencies):
        raise ValueError('Expected an Android x86_64 FFmpeg Codec2 executable with VA support')
    return {
        'base_revision': 9,
        'revision': 10,
        'derivation': 'HEVC input buffer candidate built from the pinned codec project for an r9 repack',
        'changes': [{
            'path': TARGET,
            'reason': '0024 requests 8 MiB for HEVC input so large UHD access units fit in one buffer',
            'before': R9_SHA256,
            'input': MODULE,
            'sha256': digest,
        }],
    }


def build(source: Path, out: Path, stage: Path) -> None:
    if stage.exists() or stage.is_symlink():
        raise FileExistsError('Choose a new staging directory')
    for path in [source / 'build/envsetup.sh', source / 'device/local/nuc10_tv/lineage_nuc10_tv.mk',
                 out / 'nuc-source-manifest.xml']:
        if not path.is_file():
            raise FileNotFoundError(f'Missing Android build input {path}')
    if platform.system() != 'Linux' or platform.machine() != 'x86_64':
        raise OSError('Use the prepared x86_64 Linux Android build host')
    readelf = shutil.which('readelf') or shutil.which('llvm-readelf')
    if not readelf:
        raise FileNotFoundError('Install binutils or LLVM to verify the service dependencies')
    env = dict(os.environ, OUT_DIR=str(out), SKIP_AG_DOWNLOADS='true', NINJA_HIGHMEM_NUM_JOBS='1',
               NUC_BUILD_LOW_MEMORY='1', BUILD_USERNAME='stremiobox-builder', BUILD_HOSTNAME='stremiobox-build')
    command = 'source build/envsetup.sh && lunch lineage_nuc10_tv bp4a userdebug && m -j4 "$1"'
    subprocess.run(['bash', '-c', command, 'build-hevc', MODULE], cwd=source, env=env, check=True)
    check_source(source)
    product = out / 'target/product/nuc10_tv'
    locations = {p.resolve() for p in (product / TARGET, product / 'vendor/bin/hw' / MODULE) if p.is_file()}
    if len(locations) != 1 or not next(iter(locations)).is_relative_to(product.resolve()):
        raise FileNotFoundError('Expected a single installed service in the nuc10_tv product output')
    executable = next(iter(locations))
    report = subprocess.check_output([readelf, '-W', '-l', '-d', executable],
                                     env=dict(os.environ, LC_ALL='C'), text=True)
    binary = executable.read_bytes()
    spec = changes(binary, report)
    stage.mkdir(parents=True, exist_ok=False)
    (stage / MODULE).write_bytes(binary)
    (stage / 'changes.json').write_text(json.dumps(spec, indent=2) + '\n', encoding='utf-8')
    print('Staged', MODULE, spec['changes'][0]['sha256'])
    print('Run the image repack and device checks before publishing a release.')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path, help='Android source root after platform preparation')
    parser.add_argument('--out-dir', type=Path, help='Prepared Android OUT_DIR')
    parser.add_argument('--stage', type=Path, help='Build and write a new repack input directory')
    args = parser.parse_args()
    if bool(args.out_dir) != bool(args.stage):
        parser.error('Pass both --out-dir and --stage to build, or neither to check sources')
    source = args.source.resolve()
    check_source(source)
    print('Verified codec sources', SOURCE_SHA256, flush=True)
    if args.stage:
        build(source, args.out_dir.resolve(), args.stage.absolute())


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f'HEVC candidate failed: {error}')
