#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Test only the parser. Never start the idle loop or send input.
set -eu
source_dir=$(dirname "$0")
parser=$(sed -n '/^session_is_playing() {$/,/^}$/p' "$source_dir/nuc-idle-watch.sh")
[ -n "$parser" ]
eval "$parser"
for state in 3 4 5 'PLAYING(3)' 'FAST_FORWARDING(4)' 'REWINDING(5)'; do
    printf '  state=PlaybackState {state=%s, position=100}\n' "$state" | session_is_playing
done
for state in 0 1 2 6 7 11 30 35 'PAUSED(2)' 'BUFFERING(6)' 'STOPPED(1)' 'ERROR(7)'; do
    if printf '  state=PlaybackState {state=%s, position=3, actions=5}\n' "$state" | session_is_playing; then
        exit 1
    fi
done
echo 'PASS: integer and named playback states'
if [ "${1:-}" = --live ]; then
    dumpsys media_session | session_is_playing
    echo 'PASS: active playback recognized without the ALSA fallback'
fi
