# NuvioTV 1.2 HDR adapter

The r10 image supports the reviewed x86_64 builds of `com.nuvio.tv` for 1.2.0-beta.6 and 1.2.0-beta.10 on Android 16. The installer checks the APK and both native libraries. The separate bridge for 1.1.0-beta.7 remains available for its original player interface.

## Behaviour

- All 23 native methods delegate to the original player. The app still owns its mpv sessions. The JNI status codes, boxed Long getter and unboxed long setter are preserved.
- The adapter observes FFmpeg's public `color_trc` and `video_size` options when libmpv opens the decoder. It uses the existing product's x86_64 import handling, limited to the reviewed libmpv and its decoder-open entry. The original receives the same arguments. No second decoder or stream connection is needed.
- Explicit PQ or HLG in mpv takes priority. If MediaCodec loses the transfer, the adapter can use the matching source dimensions and explicit stream transfer for a single attached window. BT.2020 alone is ambiguous. A 3840×1396 SDR control reported BT.2020 on this build.
- The adapter targets a 10-bit RGB window with BT.2020 PQ output. It preserves HLG as the input transfer when converting to PQ. It saves the previous player options and window dataspace, and owns only its labelled video filter. Switching back to SDR, detaching or destroying the player restores those settings.
- Missing transfer information, incompatible builds and unsupported window formats keep normal output. The observer stops before the original surface or session is destroyed. Simultaneous players, adaptive streams that change transfer without reopening the decoder, and Dolby Vision enhancement data are outside the verified cases.

## Build and verification

Build `adapter.c` and `stream-transfer.c` together for Android x86_64. Link against Android's libc, libdl, liblog, libandroid and libnativewindow with the Android JNI headers. Use SONAME `libplayer.so`. Check the 23 exported JNI names and their native signatures against the reviewed APK before deployment. An NDK build command from this directory is below.

```sh
CC="$ANDROID_NDK_HOME/toolchains/llvm/prebuilt/linux-x86_64/bin/x86_64-linux-android35-clang"
"$CC" -shared -std=gnu11 -O2 -Wall -Wextra -Werror -fPIC -fvisibility=hidden \
  -Wl,-z,relro,-z,now -Wl,--no-undefined -Wl,-soname,libplayer.so \
  adapter.c stream-transfer.c -ldl -llog -landroid -lnativewindow -o libplayer-hdr12.so
sha256sum libplayer-hdr12.so
```

NDK r27c produces the published library. The system media watcher runs `nuc-nuvio-hdr` while Android is awake. It checks the adapter in `/system/lib64/nuc-stremio`, saves a byte-identical copy of the original library beside the app and attaches the adapter through a reversible bind mount. The next player process sees the adapter. The signed APK and app preferences stay intact. Create `/data/local/nuvio-hdr-disabled` and reboot to opt out. The [installer](install-nuvio-hdr.sh) records the exact accepted digests.

In an isolated Android 16 guest on the r10 ISO, the beta 10 player passed the sequence below with software decoding and with MediaCodec requested. Hardware video acceleration and the final HDMI signal depend on the physical machine.

For validation, alternate SDR, HDR10, SDR, HLG, SDR and HDR10 clips of the same dimensions. Include a window detach and reattach while HDR is active. Check the original status codes, 64-bit property round-trip, input transfer, output target, window dataspace and restoration of SDR settings. Android 16 guest tests sample SurfaceTexture output. Confirm the final HDMI mode on the physical display separately.
