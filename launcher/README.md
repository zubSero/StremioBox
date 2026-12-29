# StremioBox Home

Home 1.2 is a small Java launcher for Android TV with English labels, D-pad controls and no external dependencies. Package `local.stremiobox.home`, version code 3, minimum API 26, target API 35, MIT licensed.

[Home 1.1 screenshot](../docs/assets/home.png) · [Brand kit](../docs/branding.md)

## Change the main app

1. Move right from the main tile to **Change app** and press **OK**. You can also hold **OK** on the main tile.
2. Move up or down. A check mark identifies the current app. Press **OK** to save or **Back** to cancel.
3. Press **OK** on the main tile to open the selected app. Press **Down** to reach **Apps & settings**, where the other apps remain available.

Home remembers the package you pick across restarts. Without an available saved choice it shows Nuvio TV first, then Stremio. With neither installed, **Choose app** opens the picker. Home keeps your saved choice if an app disappears during an update or uninstall and restores it when available again. Choosing another app replaces the saved choice. Only Home's shortcut changes. The apps keep their own playback settings.

## Build your own APK

Install a JDK, Android SDK platform 35 and Android SDK Build Tools. No Gradle build cache is needed. Set `ANDROID_SDK_ROOT` (or pass `--sdk`), then supply your own release keystore and alias. Keep the keystore out of this repository.

```sh
export STREMIOBOX_KEY_PASSWORD='your-keystore-password'
python3 tools/build_home.py --sdk "$ANDROID_SDK_ROOT" --keystore /private/path/home.jks --alias your-alias --output out/Home.apk
```

The helper resolves `aapt2`, `d8`, `zipalign` and `apksigner` from the SDK, compiles resources and Java, aligns the APK, signs it with the supplied key and verifies the signature. Passwords are passed through environment variables; there is no embedded release key.

An in-place update must use the same signing key as the installed APK. For a different key, use a fork image containing your APK or a separate test package on a development device. The [prebuilt APK](../platform/product/stremiobox/home/StremioBoxHome.apk) in the published r9 image is Home 1.1.

## Check the selection rules

From the repository root, run these JDK commands without an Android device.

```sh
javac --release 8 -d launcher/out/tests launcher/src/local/stremiobox/home/MainApp.java launcher/tests/MainAppTest.java
java -cp launcher/out/tests local.stremiobox.home.MainAppTest
```

On a test box with both players installed, switch to Stremio, leave Home and return. Confirm that Stremio opens from the main tile and Nuvio appears once in the lower row. Open the picker again, move to Nuvio and press **Back**. Stremio should remain selected. Repeat with **OK** to switch back.
