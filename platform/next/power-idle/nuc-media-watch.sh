#!/system/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Background helper started after boot.
#
# HDMI audio: when the TV stops reporting its ELD (audio capabilities) while the
# display is on and Android is playing, the Intel HDMI codec sends no audio at
# all. A display off/on cycle makes the TV report it again. Acting only during
# playback means a TV showing another input or its own apps is never woken, and
# acting only after an ELD was seen leaves displays without HDMI audio alone.
#
# NuvioTV (optional): couple the HDR adapter after boots and app updates.
missing=0
attempts=0
tick=0
seen=0
while true; do
    if [ $((tick % 12)) = 0 ] && [ ! -e /data/local/nuc-idle/disabled ]; then
        sh /system/bin/nuc-idle-watch >/dev/null 2>&1 &
    fi
    if dumpsys power 2>/dev/null | grep '^  mWakefulness=Asleep$' >/dev/null; then
        missing=0
        tick=$((tick + 1))
        sleep 5
        continue
    fi
    if [ $((tick % 12)) = 0 ]; then
        /system/bin/nuc-nuvio-hdr >/dev/null 2>&1
    fi
    tick=$((tick + 1))
    sleep 5
    if dumpsys power 2>/dev/null | grep '^  mWakefulness=Asleep$' >/dev/null; then
        missing=0
        continue
    fi
    if grep -qs 'monitor_present.*1' /proc/asound/card*/eld#*; then
        seen=1
        missing=0
        attempts=0
        continue
    fi
    [ "$seen" = 1 ] || continue
    display=0
    for c in /sys/class/drm/card*-*; do
        [ "$(cat "$c/status" 2>/dev/null)" = connected ] &&
            [ "$(cat "$c/dpms" 2>/dev/null)" = On ] && display=1
    done
    if [ "$display" = 1 ] && grep -qs RUNNING /proc/asound/card*/pcm*p/sub0/status; then
        missing=$((missing + 1))
    else
        missing=0
    fi
    # Two checks in a row (about 10 s); at most three tries until the ELD returns.
    if [ "$missing" -ge 2 ] && [ "$attempts" -lt 3 ]; then
        log -t nuc-media-watch "HDMI ELD missing during playback; cycling the display"
        input keyevent KEYCODE_SLEEP
        sleep 3
        input keyevent KEYCODE_WAKEUP
        attempts=$((attempts + 1))
        missing=0
        sleep 20
    fi
done
