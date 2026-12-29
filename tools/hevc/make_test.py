#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Create three HEVC Main 10 test clips and their offscreen comparison data."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import shutil
import subprocess

from prepare_check import MIB, prepare, require

WIDTH, HEIGHT, FRAMES = 3832, 1632, 36
PIECES = {43: 1, 37: 2, 33: 3}


def picture():
    # Keep narrow reference tracks at the sampling positions amid high-frequency detail.
    rng = random.Random(301)
    levels = bytes(32 + x * 192 // 256 for x in range(256))
    y = bytearray(rng.randbytes(WIDTH * HEIGHT).translate(levels))
    for column in range(96):
        x = int((column + 0.5) * WIDTH / 96)
        for row in range(0, HEIGHT, 32):
            code = 52 + ((column * 29 + (row // 32) * 59) % 155)
            for dx in range(-3, 4):
                first = row * WIDTH + x + dx
                y[first:first + 32 * WIDTH:WIDTH] = bytes([code]) * 32
    u = b''.join(bytes([(103, 143, 161, 113)[i % 4]]) * (WIDTH // 2 * 16)
                 for i in range(HEIGHT // 32))
    return bytes(y), u, u[::-1]


def encode(ffmpeg, qp, destination):
    y, u, v = picture()
    options = ('pools=2:frame-threads=2:ctu=64:min-cu-size=8:log-level=error:wpp=1:sao=0:'
               f'qp={qp}:ipratio=1.0:scenecut=0:keyint=120:info=0:bframes=3:aud=1')
    args = [ffmpeg, '-v', 'error', '-nostdin', '-n', '-f', 'rawvideo', '-s', f'{WIDTH}x{HEIGHT}',
            '-pix_fmt', 'yuv420p', '-framerate', '24000/1001', '-i', 'pipe:0', '-frames:v', str(FRAMES),
            '-an', '-sn', '-c:v', 'libx265', '-pix_fmt', 'yuv420p10le', '-preset', 'ultrafast',
            '-color_range', 'tv', '-colorspace', 'bt2020nc', '-color_primaries', 'bt2020',
            '-color_trc', 'smpte2084', '-x265-params', options, str(destination)]
    with subprocess.Popen(args, stdin=subprocess.PIPE) as proc:
        try:
            for i in range(FRAMES):
                # Move a luma stripe and a small chroma marker with each frame.
                k = WIDTH * (32 + (i * 71) % 1500)
                offset = (i * 8) % 1000
                proc.stdin.write(y[:k] + bytes([64 if i % 2 else 218]) * (WIDTH * 8) + y[k + WIDTH * 8:])
                proc.stdin.write(u[:offset] + bytes([176]) * 32 + u[offset + 32:])
                proc.stdin.write(v)
            proc.stdin.close()
            require(proc.wait(timeout=45) == 0, 'HEVC encoding failed')
        except BaseException:
            proc.kill()
            raise


def inspect(ffprobe, path, qp):
    fields = 'stream=codec_name,profile,width,height,coded_width,coded_height,pix_fmt:packet=pts,size,flags'
    data = json.loads(subprocess.check_output([ffprobe, '-v', 'error', '-show_entries', fields,
                                               '-of', 'json', str(path)], timeout=30))
    stream, = data['streams']
    require(stream['codec_name'] == 'hevc' and stream['profile'] == 'Main 10'
            and stream['pix_fmt'] == 'yuv420p10le', 'Unexpected codec or bit depth')
    require(stream['coded_width'] == stream['width'] == WIDTH and
            stream['coded_height'] == stream['height'] == HEIGHT, 'Unexpected test geometry')
    packets = data['packets']
    require(len(packets) == FRAMES and 'K' in packets[0]['flags'], 'Expected one initial keyframe')
    sizes = [int(p['size']) for p in packets]
    require(max(sizes) == sizes[0] and max(sizes[1:]) < MIB, 'Unexpected large inter frame')
    pieces = (sizes[0] + MIB - 1) // MIB
    require(pieces == PIECES[qp], f'Unexpected first packet size {sizes[0]} for QP {qp} on this x265 build')
    report = dict(file=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                  frames=FRAMES, geometry=[WIDTH, HEIGHT], idrsum=sizes[0],
                  max_other=max(sizes[1:]), pieces=pieces)
    with path.with_suffix('.json').open('x', encoding='utf-8') as fp:
        json.dump(report, fp, indent=2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ffmpeg', default=shutil.which('ffmpeg'))
    parser.add_argument('--ffprobe', default=shutil.which('ffprobe'))
    parser.add_argument('--output', type=Path, required=True, help='New output directory')
    args = parser.parse_args()
    if not args.ffmpeg or not args.ffprobe:
        parser.error('Provide ffmpeg and ffprobe or put both on PATH.')
    args.output.mkdir(parents=True, exist_ok=False)
    for qp in PIECES:
        movie = args.output / f'hevc-{WIDTH}x{HEIGHT}-qp{qp}-{FRAMES}.mkv'
        encode(args.ffmpeg, qp, movie)
        inspect(args.ffprobe, movie, qp)
        prepare(args.output, qp, args.ffmpeg)


if __name__ == '__main__':
    main()
