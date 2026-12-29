#!/system/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Called by the NUC's existing media watcher. Only the reviewed native pair
# and APK may use this JNI interface. Never stop or restart the app.
set -eu
base=/system/lib64/nuc-stremio
[ ! -e /data/local/nuvio-hdr-disabled ] || exit 0
apk=$(pm path com.nuvio.tv 2>/dev/null | sed -n 's/^package://p' | head -1)
case "$apk" in /data/app/*/com.nuvio.tv-*/base.apk) ;; *) exit 0 ;; esac
lib=${apk%/*}/lib/x86_64
live=$lib/libplayer.so
backup=$lib/libplayer.nuvio-original.so
[ -f "$live" ] && [ -f "$lib/libmpv.so" ] || exit 0
if grep -Fq " $live " /proc/self/mounts; then exit 0; fi

digest() {
    sha256sum "$1" | cut -d' ' -f1
}
expected=$(digest "$live")
case "$expected" in
    d2994bfa7f47d5b2df51336f0ded8e4d84199054a5b209ba5c6270a4d11d1257)
        [ "$(digest "$lib/libmpv.so")" = d46120d545191128d54d06352bdff57be49dd42052ca87abb6aa9103c215b74d ] || exit 0
        case "$(digest "$apk")" in
            4c9ff50b3b60fe1bec0344fd53c9daae9250aa239a1acd8add06d9f482f657ce) version=1.2.0-beta.6 ;;
            1d0ca386e4dfb0b645c3f478c460c51f8e884430f01fe98ee2394bcd1238f005) version=1.2.0-beta.10 ;;
            *) log -t nuvio-hdr "APK not reviewed, leaving Nuvio unchanged"; exit 0 ;;
        esac
        adapter=$base/libplayer-hdr12.so
        required=b63ab3b6730b0e674c46ca67b304586ad0f4736dd41929b47f0936bcae57045e
        ;;
    0fc8597443daa197da457efed7819a1ee3e2c662bccef6d79954d76c63f26a84)
        version=1.1.0-beta.7
        adapter=$base/libplayer-nuvio.so
        required=7650d17015a0e244929bd0b673825a120b574fea5d3ac0512553bc898fbfa56b
        ;;
    *) log -t nuvio-hdr "Native player not reviewed, leaving Nuvio unchanged"; exit 0 ;;
esac
[ -f "$adapter" ] && [ "$(digest "$adapter")" = "$required" ] || exit 1

# A mount changes new opens only. Defer if the app is still starting up.
for pid in $(pidof com.nuvio.tv 2>/dev/null || true); do
    grep -Fq " $live" "/proc/$pid/maps" || exit 0
done
[ ! -L "$backup" ] || exit 1
if [ ! -e "$backup" ]; then
    tmp=$(mktemp "$lib/.nuvio-original.XXXXXX")
    trap 'rm -f "$tmp"' EXIT
    cp "$live" "$tmp"
    [ "$(digest "$tmp")" = "$expected" ] || exit 1
    chown system:system "$tmp"
    chmod 755 "$tmp"
    chcon u:object_r:apk_data_file:s0 "$tmp"
    mv "$tmp" "$backup"
    trap - EXIT
fi
[ ! -L "$backup" ] && [ "$(digest "$backup")" = "$expected" ] || exit 1
[ ! -e /data/local/nuvio-hdr-disabled ] || exit 0
[ "$(pm path com.nuvio.tv | head -1)" = "package:$apk" ] || exit 0
if grep -Fq " $live " /proc/self/mounts; then exit 0; fi
[ "$(digest "$live")" = "$expected" ] || exit 0
mount -o bind "$adapter" "$live"
if [ "$(digest "$live")" != "$(digest "$adapter")" ]; then
    umount "$live"
    exit 1
fi
log -t nuvio-hdr "Verified HDR adapter for Nuvio $version ready on next process start"
