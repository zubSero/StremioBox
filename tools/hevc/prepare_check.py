# SPDX-License-Identifier: MIT
"""Convert only the three local make_test.py files into self-contained test inputs.
Each file contains HEVC data and a software-decoded 96 by 816 luminance reference.
Decode reference frames before making any data available to Android.
"""
from pathlib import Path
import hashlib
import json
import struct
import subprocess

START = b"\x00\x00\x00\x01"
MIB = 1024 * 1024

def require(condition, message):
    if not condition:
        raise ValueError(message)

def number(data):
    return int.from_bytes(data, "big")

def vint(data, offset, tag=False):
    require(offset < len(data) and data[offset], "Bad EBML size")
    n = 9 - data[offset].bit_length()
    require(offset + n <= len(data), "Short EBML size")
    value = number(data[offset:offset+n])
    return (value if tag else value ^ (1 << (7*n))), offset+n

def elements(data):
    offset = 0
    while offset < len(data):
        tag, offset = vint(data, offset, True)
        size, offset = vint(data, offset)
        require(offset+size <= len(data), "Short EBML element")
        yield tag, data[offset:offset+size]
        offset += size

def codec_header(cfg):
    require(len(cfg) >= 23 and cfg[0] == 1 and cfg[21] & 3 == 3, "Expected four-byte NAL sizes")
    at, units = 23, {}
    for _ in range(cfg[22]):
        require(at + 3 <= len(cfg), "Incomplete HEVC array")
        kind = cfg[at] & 63
        count = number(cfg[at+1:at+3])
        at += 3
        for _ in range(count):
            n = number(cfg[at:at+2])
            at += 2
            require(2 <= n <= len(cfg)-at and cfg[at] >> 1 & 63 == kind, "Bad HEVC header")
            units.setdefault(kind, []).append(START + cfg[at:at+n])
            at += n
    require(at == len(cfg) and {32, 33, 34} <= units.keys(), "Invalid HEVC parameter sets")
    return b"".join(b"".join(units[t]) for t in (32, 33, 34))

def packet(block):
    track, p = vint(block, 0)
    require(track == 1 and len(block) > p+3 and not block[p+2] & 6, "Expected one video track without lacing")
    delta = int.from_bytes(block[p:p+2], "big", signed=True)
    p += 3
    units = []
    while p < len(block):
        n = number(block[p:p+4])
        p += 4
        require(2 <= n <= len(block)-p, "Bad NAL size")
        units.append(START+block[p:p+n])
        p += n
    return delta, b"".join(units)

def unpack(blob):
    # This parser intentionally accepts only the generated single-track files.
    segment = next(v for k, v in elements(blob) if k == 0x18538067)
    tracks = next(v for k, v in elements(segment) if k == 0x1654ae6b)
    desc, = [dict(elements(v)) for k, v in elements(tracks) if k == 0xae]
    shape = dict(elements(desc[0xe0]))
    require(desc[0x86] == b"V_MPEGH/ISO/HEVC" and number(shape[0xb0]) == 3832 and
            number(shape[0xba]) == 1632, "Unexpected test video")
    frames = []
    for k, cluster in elements(segment):
        if k != 0x1f43b675:
            continue
        base = None
        for tag, b in elements(cluster):
            if tag == 0xe7:
                base = number(b)
            if tag == 0xa0:
                b = dict(elements(b))[0xa1]
            elif tag != 0xa3:
                continue
            require(base is not None, "Block without a cluster timecode")
            delta, data = packet(b)
            frames.append((base + delta, data))
    return codec_header(desc[0x63a2]), frames

def prepare(directory, qp, ff):
    movie = directory / f"hevc-3832x1632-qp{qp}-36.mkv"
    meta = json.loads(movie.with_suffix(".json").read_text(encoding="utf-8"))
    require(0 < movie.stat().st_size <= 12*MIB, "Unexpected pattern size")
    blob = movie.read_bytes()
    require(hashlib.sha256(blob).hexdigest() == meta["sha256"], "Input changed")
    hdr, frames = unpack(blob)
    times = sorted(t for t, _ in frames)
    require(len(frames) == len(set(times)) == 36 and times[0] == 0 and
            all(b-a in (41, 42) for a,b in zip(times, times[1:])), "Bad test timestamps")
    pieces = {43: 1, 37: 2, 33: 3}[qp]
    require(len(frames[0][1]) == meta["idrsum"] and (pieces-1)*MIB < len(frames[0][1]) <= pieces*MIB
            and max(len(v) for _,v in frames[1:]) < MIB, "Unexpected test groups")
    video = struct.pack(">IIII", 36, 3832, 1632, len(hdr)) + hdr
    video += b"".join(struct.pack(">II", t, len(v)) + v for t, v in frames)
    cmd = [ff, "-v", "error", "-xerror", "-nostdin", "-threads", "4", "-i", str(movie),
           "-an", "-sn", "-vsync", "0", "-vf", "scale=96:816:flags=neighbor:in_color_matrix=bt2020:out_range=full",
           "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    rgb = subprocess.check_output(cmd, timeout=40)
    require(len(rgb) == 36*96*816*3, "Incomplete software decode")
    ref = bytes((54*r + 183*g + 19*b + 128) >> 8 for r,g,b in zip(rgb[0::3], rgb[1::3], rgb[2::3]))
    dest = directory / f"pattern{qp}.bin"
    with dest.open("xb") as f:
        f.write(b"HEVCCHK1" + struct.pack(">II", pieces, len(video)) + video + ref)
    print(dest.name, "first frame", len(frames[0][1]), "bytes", "total", dest.stat().st_size)
