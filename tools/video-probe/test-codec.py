#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise the patched decoder functions and input handling with simulated VA/FFmpeg/C2."""
from pathlib import Path
import argparse
import hashlib
import subprocess
import tempfile

repo = Path(__file__).resolve().parents[2]
patch = repo / 'platform/next/0023-codec-va-frame-integrity.patch'
base_digest = 'e930460d30d5a69a96e4d50b27165d7921816535bc585d70bb95d50bc9c828dc'

pre = r'''
#include <cassert>
#include <cinttypes>
#include <cerrno>
#include <cstdio>
#include <memory>
#include <map>
#include <deque>
#include <vector>
#define AVERROR_INVALIDDATA (-1094995529)
constexpr int C2_CORRUPTED = 12;
#define DEBUG_FRAMES 1
#define ALOGD(...) std::fprintf(stderr,__VA_ARGS__)
#define ALOGE ALOGD
#define ALOGW ALOGD
using VAStatus=int; using VASurfaceID=uint32_t; using c2_status_t=int;
enum { VA_STATUS_SUCCESS=0, AV_FRAME_FLAG_CORRUPT=1, C2_OK=0, C2_BAD_STATE, C2_NO_MEMORY, C2_OMITTED, AV_CODEC_ID_AV1, AV_NOPTS_VALUE=-1 };
#define AVERROR(e) (-(e))
int result, calls=0;
VAStatus vaSyncSurface(void *,VASurfaceID id){ assert(id==7); ++calls; return result; }
struct AVVAAPIDeviceContext { void *display=nullptr; };
struct Device{void *hwctx;};
struct AVHWFramesContext {Device *device_ctx;};
struct Context {AVHWFramesContext *data;};
struct Frame { Context *hw_frames_ctx; uintptr_t data[4]={0,0,0,7}; int width=3840,height=1396,flags=0,decode_error_flags=0; };
struct C2GraphicBlock{};
struct C2Buffer{};
struct C2Rect { C2Rect(int w,int h){assert(w==3840 && h==1396);} };
std::shared_ptr<C2Buffer> createGraphicBuffer(std::shared_ptr<C2GraphicBlock> b,C2Rect){assert(b);return std::make_shared<C2Buffer>();}
struct C2ReadView { uint8_t bytes[10]; const uint8_t *data(){return bytes;} unsigned capacity(){return sizeof(bytes);} };
struct Packet {uint8_t *data;int size;int64_t pts,dts;};
struct Codec { bool opened=true; int codec_id=0; bool hw_device_ctx=true; };
bool avcodec_is_open(Codec *c){return c->opened;}
int flushed=0;
void avcodec_flush_buffers(Codec *){ ++flushed; }
Packet saved,packet;
Packet *av_packet_alloc(){return &packet;}
int avcodec_send_packet(Codec *, Packet *p){saved=*p;return result;}
void av_packet_unref(Packet *p){*p={};}
const char* av_err2str(int){return "simulated";}
struct Index { int64_t value=12; int64_t peekll()const{return value;} };
struct C2FrameData {
    using flags_t=unsigned;
    static constexpr flags_t FLAG_END_OF_STREAM=4;
    flags_t flags=0;
    struct { Index frameIndex; } ordinal;
    std::vector<int> buffers{1};
};
struct Worklet { C2FrameData output; };
struct C2Work {
    C2FrameData input;
    std::vector<Worklet*> worklets;
    unsigned workletsProcessed=0;
    int result=C2_OK;
};
struct C2FFMPEGVideoDecodeComponent {
    Frame *mFrame; std::map<unsigned,std::shared_ptr<C2GraphicBlock>> mHeldSurfaces;
    bool mEOSSignalled=true; std::deque<int> mPendingWorkQueue{1,2};
    Codec *mCtx=nullptr; Packet *mPacket=nullptr; bool mAV1CanUseHwaccel=true;
    void onReset() {}
    void submit(const std::unique_ptr<C2Work>&, C2ReadView&, bool&, bool&);
    int sendInputBuffer(C2ReadView*,int64_t); int onFlush_sm(); std::shared_ptr<C2Buffer> getOutputBufferVAAPI();
};
'''
post = r'''
int main(){
    C2FFMPEGVideoDecodeComponent c; Codec codec;
    c.onFlush_sm();assert(!flushed && !c.mEOSSignalled && c.mPendingWorkQueue.empty());
    c.mCtx=&codec; c.mPendingWorkQueue.push_back(3);c.mEOSSignalled=true;
    c.onFlush_sm();assert(flushed==1 && !c.mEOSSignalled && c.mPendingWorkQueue.empty());
    result=-EAGAIN; assert(c.sendInputBuffer(nullptr,0)==C2_BAD_STATE && saved.size==0 && !saved.data);
    result=0; C2ReadView view;assert(c.sendInputBuffer(&view,55)==C2_OK && saved.size==10 && saved.pts==55);
    auto work=std::make_unique<C2Work>();
    Worklet w;
    work->worklets.push_back(&w);
    bool consumed=false, output=false;
    result=-EAGAIN;
    c.submit(work,view,consumed,output);
    assert(!consumed && !work->input.buffers.empty() && !work->workletsProcessed);
    result=AVERROR_INVALIDDATA;
    c.submit(work,view,consumed,output);
    assert(consumed && output && work->input.buffers.empty());
    assert(work->workletsProcessed==1 && work->result==C2_OK && w.output.buffers.empty());
    assert(w.output.ordinal.frameIndex.value==12 && w.output.flags==0);
    work->input.flags=C2FrameData::FLAG_END_OF_STREAM;
    work->input.buffers.push_back(1);
    work->workletsProcessed=0; consumed=output=false;
    c.submit(work,view,consumed,output);
    assert(consumed && output && work->workletsProcessed && w.output.flags==C2FrameData::FLAG_END_OF_STREAM);
    work->input.flags=0; work->input.buffers.push_back(1);
    work->workletsProcessed=0; consumed=output=false; result=0;
    c.submit(work,view,consumed,output);
    assert(consumed && output && !work->workletsProcessed && work->input.buffers.empty());
    AVVAAPIDeviceContext va;Device d{&va};AVHWFramesContext h{&d};Context ctx{&h};Frame frame{&ctx};
    c.mFrame=&frame;
    assert(!c.getOutputBufferVAAPI() && !calls);
    auto &block=c.mHeldSurfaces[7];
    assert(!c.getOutputBufferVAAPI() && !calls);
    block=std::make_shared<C2GraphicBlock>();result=-1;
    assert(!c.getOutputBufferVAAPI() && calls==1 && block);
    result=0; frame.flags=AV_FRAME_FLAG_CORRUPT;
    assert(!c.getOutputBufferVAAPI() && calls==2 && block);
    frame.flags=0;frame.decode_error_flags=4;
    assert(!c.getOutputBufferVAAPI() && calls==3 && block);
    frame.decode_error_flags=0;
    assert(c.getOutputBufferVAAPI() && calls==4 && !block);
    puts("PASS 14 host codec scenarios");
}
'''


def run(source, work):
    # Work in a copy so neither git apply nor compilation modifies the checkout.
    src = Path('codec2/C2FFMPEGVideoDecodeComponent.cpp')
    text = (source / src).read_text(encoding='utf-8')
    if hashlib.sha256(text.encode()).hexdigest() != base_digest:
        raise SystemExit('Expected the pinned, unpatched stagefright-plugins decoder')
    (work / 'codec2').mkdir()
    for path in (source / 'codec2').glob('C2FFMPEGVideo*'):
        if path.suffix in ('.h', '.cpp'):
            (work / 'codec2' / path.name).write_text(
                path.read_text(encoding='utf-8'), encoding='utf-8')
    for ident in ('0002', '0016'):
        base = next((repo / 'platform/patches').glob(ident + '-*.patch'))
        subprocess.run(['git', 'apply', base], cwd=work, check=True)
    subprocess.run(['git', 'apply', patch], cwd=work, check=True)

    # Extract the methods verbatim so changes to the candidate are exercised.
    cpp = (work / src).read_text(encoding='utf-8')
    methods = []
    for name in ('sendInputBuffer', 'onFlush_sm', 'getOutputBufferVAAPI'):
        start = cpp.index(' C2FFMPEGVideoDecodeComponent::' + name + '(')
        methods.append(cpp[cpp.rindex('\n', 0, start) + 1:cpp.index('\n}', start) + 2])
    start = cpp.index('static void fillEmptyWork(')
    methods.append(cpp[start:cpp.index('\n}', start) + 2])
    start = cpp.index('            if (!inputConsumed) {', cpp.index('::process('))
    end = cpp.index('            if (outputAvailable)', start)
    methods.append('''
void C2FFMPEGVideoDecodeComponent::submit(const std::unique_ptr<C2Work>& work,
        C2ReadView& rView, bool& inputConsumed, bool& outputAvailable) {
    c2_status_t err = C2_OK;
''' + cpp[start:end] + '}\n')
    (work / 'test.cpp').write_text(pre + '\n'.join(methods) + post, encoding='utf-8')
    subprocess.run(['g++', '-std=c++17', '-Wall', '-Werror', '-fsanitize=undefined',
                    '-fno-sanitize-recover=all', work / 'test.cpp', '-o', work / 'test'],
                   check=True)
    subprocess.run([work / 'test'], check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='clean external/stagefright-plugins tree')
    with tempfile.TemporaryDirectory() as tmp:
        run(parser.parse_args().source.resolve(), Path(tmp))
