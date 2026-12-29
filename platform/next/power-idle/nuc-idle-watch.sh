#!/system/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Keep Android display standby and release idle players. This NUC's S3 resumes
# spontaneously with "Resume cause unknown". Entering S3 and injecting WAKEUP
# on every return repeatedly lights the TV, even without user input. Leave
# hardware suspend to a separately validated implementation with wake attribution.
base=/data/local/nuc-idle
lock=/dev/nuc-idle-watch
startup_grace=120
idle_seconds=900
idle_power_seconds=60
cleanup_delay=20
poll_seconds=10

seconds() {
    read -r value _ < /proc/uptime
    echo "${value%.*}"
}

report() {
    printf '%s %s\n' "$(seconds)" "$*" > "$base/status.tmp"
    mv "$base/status.tmp" "$base/status"
    log -t nuc-idle-watch "$*"
}

restore_cpu() {
    [ -r "$base/cpu-before" ] || return 0
    while read policy preference; do
        case "$policy" in policy[0-9]*) ;; *) continue ;; esac
        target=/sys/devices/system/cpu/cpufreq/$policy/energy_performance_preference
        [ -w "$target" ] && printf '%s\n' "$preference" > "$target"
    done < "$base/cpu-before"
    return 0
}

quiet_cpu() {
    for target in /sys/devices/system/cpu/cpufreq/policy*/energy_performance_preference; do
        [ -w "$target" ] && echo balance_power > "$target"
    done
    return 0
}

power_snapshot() {
    power=$(dumpsys power 2>/dev/null) || return 1
    printf '%s\n' "$power" | grep '^  mWakefulness=Asleep$' >/dev/null || return 1
    printf '%s\n' "$power" | grep '^  mWakefulnessChanging=false$' >/dev/null
}

session_is_playing() {
    # Android 16 uses e.g. PLAYING(3). Older builds log the integer alone.
    # Match the transport state, never the playback position or a media title.
    grep -E 'PlaybackState[[:space:]]*\{[[:space:]]*state=(3|4|5|PLAYING\(3\)|FAST_FORWARDING\(4\)|REWINDING\(5\))(,|[[:space:]}])' >/dev/null
}

media_is_active() {
    # Media3/Android publishes actual transport state for Nuvio and Stremio.
    # Paused, stopped and buffering alone must not reset the inactivity timer.
    # If the service cannot be read, defer automatic sleep rather than cut off
    # an unknown playback session. Explicit Android sleep remains unaffected.
    sessions=$(timeout 5 dumpsys media_session 2>/dev/null) || return 0
    if printf '%s\n' "$sessions" | session_is_playing; then
        return 0
    fi
    # Include music and native players that do not publish a media session.
    for pcm in /proc/asound/card*/pcm*p/sub*/status; do
        [ -r "$pcm" ] || continue
        grep -E '^state:[[:space:]]+RUNNING$' "$pcm" >/dev/null && return 0
    done
    return 1
}

consider_inactivity() {
    printf '%s\n' "$power" |
        grep -E '^  mWakefulness=(Awake|Dreaming|Dozing)$' >/dev/null || return 0
    stamp=$(printf '%s\n' "$power" |
        sed -n 's/^[[:space:]]*lastUserActivityTime=\([0-9][0-9]*\).*/\1/p')
    [ -n "$stamp" ] || return 0
    if [ "$stamp" != "$last_activity_stamp" ]; then
        last_activity_stamp=$stamp
        idle_since=$now
        if [ "$idle_power" -eq 1 ]; then restore_cpu; idle_power=0; fi
    fi
    if media_is_active; then
        idle_since=$now
        if [ "$idle_power" -eq 1 ]; then restore_cpu; idle_power=0; fi
        return 0
    fi
    if [ $((now - idle_since)) -ge "$idle_power_seconds" ] && [ "$idle_power" -eq 0 ]; then
        quiet_cpu
        idle_power=1
        report 'idle: reduced CPU power preference; no playback or input for 60s'
    fi
    [ $((now - idle_since)) -ge "$idle_seconds" ] || return 0
    # Re-read input/activity immediately before the normal Android sleep key.
    # This also handles players that leave KEEP_SCREEN_ON set after pausing.
    power_snapshot && return 0
    current_stamp=$(printf '%s\n' "$power" |
        sed -n 's/^[[:space:]]*lastUserActivityTime=\([0-9][0-9]*\).*/\1/p')
    [ "$current_stamp" = "$last_activity_stamp" ] || return 0
    media_is_active && return 0
    input keyevent KEYCODE_SLEEP
    idle_since=$now
    report 'inactive: no playback or input for 15 minutes; requested Android sleep'
}

cleanup() {
    restore_cpu
    rm -f "$lock/pid"
    rmdir "$lock" 2>/dev/null
}

# Keep mutable state separate from the system script. Respect the opt-out marker.
umask 077
[ ! -L "$base" ] || exit 1
[ -d "$base" ] || mkdir -m 700 "$base" || exit 1
[ "$(stat -c %u "$base")" = 0 ] || exit 1
chmod 700 "$base" || exit 1
[ ! -f "$base/disabled" ] || exit 0
if ! mkdir "$lock" 2>/dev/null; then
    oldpid=$(cat "$lock/pid" 2>/dev/null)
    case "$oldpid" in ''|*[!0-9]*) exit 0 ;; esac
    if kill -0 "$oldpid" 2>/dev/null &&
       tr '\000' ' ' < "/proc/$oldpid/cmdline" 2>/dev/null |
           grep -F "/system/bin/nuc-idle-watch" >/dev/null; then exit 0; fi
    rm -f "$lock/pid"
    rmdir "$lock" 2>/dev/null || exit 0
    mkdir "$lock" 2>/dev/null || exit 0
fi
echo $$ > "$lock/pid"
trap 'cleanup' EXIT
trap 'exit 0' HUP INT TERM

# Restrict the hardware-specific wake settings to the verified NUC.
if [ "$(cat /sys/class/dmi/id/product_name 2>/dev/null)" = NUC10i5FNH ]; then
    for wake in /sys/bus/usb/devices/1-10/power/wakeup \
                /sys/bus/pci/devices/0000:00:14.0/power/wakeup \
                /sys/bus/pci/devices/0000:00:1f.6/power/wakeup; do
        [ -w "$wake" ] && echo enabled > "$wake"
    done
    ethtool -s eth0 wol g >/dev/null 2>&1
fi

# Remember this boot's CPU preferences before entering the low-power state.
# A watchdog restart on the same boot must retain the original preferences.
boot_id=$(cat /proc/sys/kernel/random/boot_id) || exit 1
if [ "$boot_id" != "$(cat "$base/cpu-boot" 2>/dev/null)" ]; then
    : > "$base/cpu-before.tmp" || exit 1
    for policy in /sys/devices/system/cpu/cpufreq/policy*; do
        knob=$policy/energy_performance_preference
        [ -r "$knob" ] && printf '%s %s\n' "${policy##*/}" "$(cat "$knob")" >> "$base/cpu-before.tmp"
    done
    mv "$base/cpu-before.tmp" "$base/cpu-before" || exit 1
    echo "$boot_id" > "$base/cpu-boot"
fi

restore_cpu
ready_at=$(( $(seconds) + startup_grace ))
asleep_since=0
players_cleaned=0
mode=starting
idle_since=$(seconds)
last_activity_stamp=
idle_power=0
report 'started: quiet CPU after 1m idle; Android standby after 15m; kernel suspend disabled'

while [ ! -f "$base/disabled" ]; do
    sleep "$poll_seconds"
    now=$(seconds)
    [ "$now" -ge "$ready_at" ] || continue
    if ! power_snapshot; then
        if [ "$mode" != awake ]; then
            restore_cpu
            idle_power=0
            idle_since=$now
            report awake
        fi
        mode=awake
        asleep_since=0
        players_cleaned=0
        consider_inactivity
        continue
    fi
    if [ "$asleep_since" -eq 0 ]; then
        asleep_since=$now
        mode=standby
        report 'standby: waiting for settled Android sleep'
    fi
    elapsed=$((now - asleep_since))
    if [ "$elapsed" -ge "$cleanup_delay" ] && [ "$players_cleaned" -eq 0 ]; then
        # Android has already paused its UI. A fresh check avoids stopping a
        # player after a user has woken the device during the grace period.
        power_snapshot || continue
        for package in com.nuvio.tv com.stremio.one; do
            power_snapshot || break
            if [ -n "$(pidof "$package")" ]; then
                am force-stop --user 0 "$package" >/dev/null 2>&1
                report "standby: released $package"
            fi
        done
        quiet_cpu
        players_cleaned=1
        report 'standby: players stopped; quiet CPU; preserving Android sleep without kernel suspend'
    fi
done
report disabled
