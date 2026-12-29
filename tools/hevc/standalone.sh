#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Run from standalone.py in the verified, isolated build tree.
set -euo pipefail
export LC_ALL=C
aidl=$1
export S=$PWD/src T=$2
tools=$(cd "$(dirname "$0")" && pwd)
cc=$S/prebuilts/clang/host/linux-x86/clang-r547379
h=$S/hardware/interfaces
g=$PWD/gen
mkdir -p gen/{hidlgen,include/va,aidlcpp} crt obj

# Produce the same HIDL and stable AIDL interface versions as the vendor service.
(
    cd gen/hidlgen
    bison -d --defines=hidl-gen_y.h --output=hidl-gen_y.cpp "$S/system/tools/hidl/hidl-gen_y.yy"
    flex --outfile=hidl-gen_l.cpp "$S/system/tools/hidl/hidl-gen_l.ll"
    make -s -f "$tools/hidl.mk" -j6
)
for p in android.hidl.{base@1.0,manager@1.0,manager@1.1,manager@1.2,safe_union@1.0} \
    android.hardware.graphics.{common@1.0,common@1.1,common@1.2,bufferqueue@1.0,bufferqueue@2.0} \
    android.hardware.media@1.0 android.hardware.media.{omx@1.0,bufferpool@2.0,c2@1.0,c2@1.1,c2@1.2}; do
    LD_LIBRARY_PATH="$T/usr/lib/x86_64-linux-gnu/android" "$g/hidlgen/hidl-gen" \
        -o "$g/include" -Lc++-headers -randroid.hardware:"$h" -randroid.hidl:"$S/system/libhidl/transport" "$p"
done
args=(-I"$g/aidl-in" -I"$S/frameworks/native/aidl/gui")
roots=()
for spec in common:common:2 common/fmq:common.fmq:1 media/bufferpool:media.bufferpool2:2 media/c2:media.c2:1; do
    IFS=: read -r path pkg ver <<<"$spec"
    dir=$h/$path/aidl/aidl_api/android.hardware.$pkg/$ver
    args+=(-I"$dir")
    roots+=("$dir")
done
for dir in "${roots[@]}"; do
    mapfile -d '' -t inputs < <(find "$dir/android" -name '*.aidl' -print0 | sort -z)
    "$aidl" --lang=ndk -o "$g/aidlcpp" -h "$g/include" --version="$(basename "$dir")" \
        --hash="$(tail -1 "$dir/.hash")" --stability=vintf --structured --min_sdk_version=35 \
        "${args[@]}" "${inputs[@]}"
done
va=$S/hardware/intel/common/libva
bash "$va/build/gen_version.sh" "$va" "$va/va/va_version.h.in" > "$g/include/va/va_version.h"
cp "$va/va/drm/va_drm.h" "$g/include/va/"

# Android platform startup objects and headers. Do not mix in host or NDK C++ headers.
b=$S/bionic/libc
target=(--target=x86_64-linux-android36 --sysroot="$S/bionic" -O2 -Wall -ffunction-sections -fdata-sections -fPIE)
bionic=(-isystem "$b/include" -isystem "$b/kernel/uapi/asm-x86" -isystem "$b/kernel/uapi" -isystem "$b/kernel/android/uapi")
for f in crtbegin.c crtbrand.S crtend.S; do
    "$cc/bin/clang-20" "${target[@]}" -DPLATFORM_SDK_VERSION=36 -Wno-gcc-compat -I"$b" -I"$b/bionic" \
        -I"$b/private" "${bionic[@]}" -c "$b/arch-common/bionic/$f" -o "crt/${f%.*}.o"
done
"$cc/bin/ld.lld" -r crt/crtbegin.o crt/crtbrand.o -o crt/crtbegin_dynamic.o

# Two Android logging macros embed source locations in the binary. Normalize both
# to the original build paths, regardless of the contributor's working directory.
flags=("-ffile-prefix-map=$S=/root/stremiobox-r10/src"
    -ffile-prefix-map=src/external/stagefright-plugins=stagefright-plugins
    --driver-mode=g++ "${target[@]}" -nostdinc++ -std=gnu++20 -fno-exceptions -fno-rtti
    -fno-strict-aliasing -fstack-protector-strong -fvisibility-inlines-hidden -funwind-tables
    -Wno-c99-designator -Wno-deprecated-enum-enum-conversion -Wno-deprecated-anon-enum-enum-conversion
    -Wno-deprecated-declarations -Wno-unused-parameter -fno-omit-frame-pointer -ftrivial-auto-var-init=zero
    -fno-addrsig -Werror=return-type -Werror=format-security -D_FORTIFY_SOURCE=3 -DANDROID
    -D__ANDROID_VENDOR__ -D__ANDROID_VNDK__ -D__ANDROID_DEBUGGABLE__ -DANDROID_SDK_VERSION=36
    -DTARGET_CONFIG=\"config-x86_64-x86_64.h\" -DHAVE_AV_CONFIG_H -D_FILE_OFFSET_BITS=64
    -D_LARGEFILE_SOURCE -DPIC -D__STDC_CONSTANT_MACROS=1 -D__STDINT_LIMITS=1
    -Igen/include -I"$S/external/stagefright-plugins/utils")
includes=(
    frameworks/av/media/module/bufferpool/2.0/include hardware/interfaces/media/bufferpool/aidl/default/include
    frameworks/av/media/ndk/include frameworks/native/headers/media_plugin
    frameworks/av/media/codec2/{core,vndk,components/base,hal/{aidl,common,hidl/{1.0,1.1,1.2}/utils}}/include
    frameworks/av/media/{module/foundation/include,module/minijail,libstagefright/include,libmedia/include}
    frameworks/native/libs/{binder/include,binder/ndk/{include_cpp,include_platform,include_ndk,include_cpp_platform}}
    frameworks/native/libs/{nativewindow,nativebase,arect,ui,math}/include
    system/{libbase/include,core/{libsystem,libutils,libutils/binder,libcutils,libprocessgroup}/include}
    system/{logging/liblog/include,libhidl/{base,transport}/include,libhwbinder/include,libfmq/include,libfmq/base}
    hardware/{libhardware/include,libhardware/include_all,intel/common/libva}
    external/{ffmpeg,ffmpeg/android/include,minigbm,libdrm/include,libdrm/include/drm,fmtlib/include}
)
for path in "${includes[@]}"; do flags+=(-I"$S/$path"); done
flags+=(-isystem "$cc/android_libc++/platform/x86_64/include/c++/v1" -isystem "$cc/include/c++/v1" "${bionic[@]}")
objects=()
pids=()
for file in src/external/stagefright-plugins/codec2/*.cpp; do
    obj=obj/$(basename "$file" .cpp).o
    objects+=("$obj")
    "$cc/bin/clang-20" "${flags[@]}" -c "$file" -o "$obj" &
    pids+=("$!")
done
failed=0
for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
if ((failed)); then exit 1; fi

# Use only the shared objects extracted from the verified system image, in the original order.
libs=()
while read -r lib; do libs+=("link/$lib"); done < link/needed
"$cc/bin/ld.lld" -m elf_x86_64 -z noexecstack -z relro -z now -z max-page-size=16384 -z separate-code \
    --build-id=md5 --eh-frame-hdr --hash-style=gnu --no-undefined --no-undefined-version --fatal-warnings \
    --gc-sections --icf=safe --exclude-libs=ALL --dynamic-linker /system/bin/linker64 -pie \
    crt/crtbegin_dynamic.o "${objects[@]}" "${libs[@]}" \
    "$cc/lib/clang/20/lib/linux/libclang_rt.builtins-x86_64-android.a" crt/crtend.o -s \
    -o obj/android.hardware.media.c2-ffmpeg-service
