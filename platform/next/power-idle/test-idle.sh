#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Run only pure timing decisions with simulated power, media and input functions.
set -eu
source_dir=$(dirname "$0")
script="$source_dir/nuc-idle-watch.sh"
decision=$(sed -n '/^consider_inactivity() {$/,/^}$/p' "$script")
limits=$(sed -n -e '/^idle_seconds=[0-9][0-9]*$/p' -e '/^idle_power_seconds=[0-9][0-9]*$/p' "$script")
[ -n "$decision" ]
idle_seconds=0
idle_power_seconds=0
eval "$limits"
eval "$decision"
[ "$idle_seconds" -eq 900 ]
[ "$idle_power_seconds" -eq 60 ]
requested=0
quiet=0
playing=0
reading=123
last_activity_stamp=
idle_since=0
idle_power=0
quiet_cpu() { quiet=1; }
restore_cpu() { quiet=0; }
report() { :; }
input() {
    [ "$*" = 'keyevent KEYCODE_SLEEP' ] || exit 1
    requested=$((requested + 1))
}
media_is_active() { [ "$playing" = 1 ]; }
snapshot() {
    power="  mWakefulness=Awake
lastUserActivityTime=$reading (0 ms ago)"
}
power_snapshot() {
    reading=$next_reading
    playing=$next_playing
    snapshot
    return 1
}
tick() {
    now=$1
    next_reading=$2
    next_playing=$3
    snapshot
    consider_inactivity
}

tick 0 123 0
[ "$last_activity_stamp" = 123 ]
[ -n "$power" ]
tick 59 123 0
[ "$quiet" = 0 ]
tick 60 123 0
[ "$quiet" = 1 ]
[ "$idle_power" = 1 ]
tick 899 123 0
[ "$requested" = 0 ]
# Input or playback between the two power reads must cancel sleep.
tick 900 124 0
[ "$requested" = 0 ]
tick 910 124 0
[ "$quiet" = 0 ]
tick 1810 124 1
[ "$requested" = 0 ]
tick 1820 124 1
[ "$quiet" = 0 ]
tick 8000 124 1
[ "$requested" = 0 ]
playing=0
tick 8899 124 0
[ "$requested" = 0 ]
tick 8900 124 0
[ "$requested" = 1 ]
[ "$idle_since" = "$now" ]
tick 8910 124 0
[ "$requested" = 1 ]
echo 'PASS idle timing, active playback and late input'
