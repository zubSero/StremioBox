// SPDX-License-Identifier: Apache-2.0
// Read the stream transfer when libmpv opens a video decoder. The MediaCodec
// output on this build loses transfer information and guesses primaries from
// resolution. Use only FFmpeg's public AVOption functions. Never read a packet,
// an application URL, or any of FFmpeg's private context layout.
#define _GNU_SOURCE
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <dlfcn.h>
#include <elf.h>
#include <link.h>
#include <sys/mman.h>
#include <unistd.h>
#include <stdatomic.h>

extern int __android_log_print(int, const char *, const char *, ...);
static int (*open_decoder)(void *, const void *, void *);
static int (*get_int)(void *, const char *, int, int64_t *);
static int (*get_size)(void *, const char *, int, int *, int *);
static int observing;
static _Atomic uint64_t stream;

void reset_stream_transfer(void) {
    atomic_store(&stream, 0);
}

int stream_transfer(int width, int height) {
    uint64_t s = atomic_load(&stream);
    if ((s >> 32) != (unsigned)width || ((s >> 8) & 0xffffff) != (unsigned)height) return 0;
    return s & 255;
}

static int open_with_colour(void *ctx, const void *codec, void *options) {
    int w = 0, h = 0;
    int64_t trc = 0;
    int video = get_size(ctx, "video_size", 0, &w, &h) == 0 && w > 0 && h > 0;
    if (video) get_int(ctx, "color_trc", 0, &trc);
    int status = open_decoder(ctx, codec, options);
    if (video && status >= 0) {
        atomic_store(&stream, ((uint64_t)w << 32) | ((uint64_t)h << 8) | (trc & 255));
        __android_log_print(4, "NuvioHdr", "Source %dx%d transfer=%d", w, h, (int)trc);
    }
    return status;
}

// Reuse the product's libmpv import handling for the reviewed x86_64 pair.
// The original function is called once with the same arguments and status.
static uintptr_t address(uintptr_t base,uintptr_t value) { return value<base?base+value:value; }
static int observe_mpv_decoder(struct dl_phdr_info *info,size_t size,void *argument) {
    (void)size;(void)argument;
    const char *base = info->dlpi_name ? strrchr(info->dlpi_name, '/') : NULL;
    if (!base || strcmp(base, "/libmpv.so")) return 0;
    const Elf64_Dyn *dynamic=NULL;
    for (int n=0;n<info->dlpi_phnum;n++)
        if (info->dlpi_phdr[n].p_type==PT_DYNAMIC) dynamic=(void *)(info->dlpi_addr+info->dlpi_phdr[n].p_vaddr);
    if (!dynamic) return 1;
    const char *strings=NULL;const Elf64_Sym *symbols=NULL;const Elf64_Rela *relocations=NULL;
    size_t relocation_size=0;int kind=0;
    for (const Elf64_Dyn *d=dynamic;d->d_tag!=DT_NULL;d++) {
        if (d->d_tag==DT_STRTAB) strings=(void *)address(info->dlpi_addr,d->d_un.d_ptr);
        if (d->d_tag==DT_SYMTAB) symbols=(void *)address(info->dlpi_addr,d->d_un.d_ptr);
        if (d->d_tag==DT_JMPREL) relocations=(void *)address(info->dlpi_addr,d->d_un.d_ptr);
        if (d->d_tag==DT_PLTRELSZ) relocation_size=d->d_un.d_val;
        if (d->d_tag==DT_PLTREL) kind=d->d_un.d_val;
    }
    if (!strings || !symbols || !relocations || kind!=DT_RELA) return 1;
    for (size_t i=0;i<relocation_size/sizeof(*relocations);i++) {
        const Elf64_Rela *r=relocations+i;
        if (ELF64_R_TYPE(r->r_info)!=R_X86_64_JUMP_SLOT) continue;
        if (strcmp(strings+symbols[ELF64_R_SYM(r->r_info)].st_name,"avcodec_open2")) continue;
        void **slot=(void **)(info->dlpi_addr+r->r_offset);
        if (*slot != (void *)open_decoder) return 1;
        size_t page_size=getpagesize();void *page=(void *)((uintptr_t)slot&~(page_size-1));
        if (mprotect(page,page_size,PROT_READ|PROT_WRITE)) return 1;
        __atomic_store_n(slot, (void *)open_with_colour, __ATOMIC_RELEASE);
        if (mprotect(page,page_size,PROT_READ)) __android_log_print(6, "NuvioHdr", "Could not restore read-only decoder import");
        observing=1;
    }
    return 1;
}

int observe_stream_transfer(void) {
    void *codec = dlopen("libavcodec.so", RTLD_NOW | RTLD_NOLOAD);
    void *util = dlopen("libavutil.so", RTLD_NOW | RTLD_NOLOAD);
    if (!codec || !util) return 0;
    open_decoder = dlsym(codec, "avcodec_open2");
    get_int = dlsym(util, "av_opt_get_int");
    get_size = dlsym(util, "av_opt_get_image_size");
    if (open_decoder && get_int && get_size) dl_iterate_phdr(observe_mpv_decoder, NULL);
    return observing;
}
