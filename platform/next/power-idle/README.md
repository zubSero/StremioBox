# Android standby on the NUC

The r10 media watcher checks HDMI audio and the optional Nuvio HDR adapter while Android is awake. It supervises one copy of the idle watcher. It skips display recovery while Android is asleep.

After a two-minute startup grace period the idle watcher polls Android every ten seconds. Playback, seeking or a running ALSA output keeps the box awake. A new user activity timestamp restarts the timer. A missing media service defers the sleep decision.

| Condition | Action |
| --- | --- |
| 60 seconds without input or playback | Ask supported CPU policies to prefer lower power. Restore the original values on activity. |
| 15 minutes without input or playback | Recheck input and playback, then send Android's sleep key. Paused and buffering sessions alone count as idle. |
| 20 seconds of settled Android sleep | Check sleep again before stopping any remaining Nuvio or Stremio processes. Keep app data. |
| Wake | Restore the CPU preferences saved for this boot and restart the timer. |

This uses Android screen standby. The NUC remains powered and can still use electricity. Kernel S3 is disabled in this helper because the test NUC woke unexpectedly during earlier trials.

Inspect `/data/local/nuc-idle/status` on a test box. To opt out, create `/data/local/nuc-idle/disabled` as root. The running helper restores its CPU preferences when it exits. Removing that file allows the media watcher to restart the helper.

Run `sh platform/next/power-idle/test-session.sh` and `sh platform/next/power-idle/test-idle.sh` on Linux. The tests use simulated sessions, user activity and time. They never send input to a device.
