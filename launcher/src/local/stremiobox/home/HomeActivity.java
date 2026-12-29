/* SPDX-License-Identifier: MIT */
package local.stremiobox.home;

import android.app.Activity;
import android.app.Dialog;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.View;
import android.widget.*;
import java.io.InputStream;
import java.text.DateFormat;
import java.util.*;

/** Dependency-free Android TV home, controlled entirely with the D-pad. */
public final class HomeActivity extends Activity {
    private static final String MAIN_PACKAGE = "main_package";
    private final Handler handler = new Handler(Looper.getMainLooper());
    private TextView clock;
    private LinearLayout apps;
    private View primary;
    private ImageView logo;
    private TextView play;
    private TextView change;
    private Dialog picker;
    private final Map<String, App> available = new LinkedHashMap<>();
    private final BroadcastReceiver packages = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) {
            if (Intent.ACTION_PACKAGE_REMOVED.equals(intent.getAction())
                    && intent.getBooleanExtra(Intent.EXTRA_REPLACING, false)) return;
            refresh();
        }
    };
    private final Runnable tick = new Runnable() {
        @Override public void run() {
            if (clock != null) clock.setText(DateFormat.getTimeInstance(DateFormat.SHORT).format(new Date()));
            handler.postDelayed(this, 15000);
        }
    };

    private int dp(float n) { return Math.round(n * getResources().getDisplayMetrics().density); }
    private TextView text(String s, int size, int color) {
        TextView t = new TextView(this); t.setText(s); t.setTextSize(size);
        t.setTextColor(color); t.setFontFeatureSettings("kern"); return t;
    }
    private GradientDrawable background(int color, int stroke) {
        GradientDrawable d = new GradientDrawable(); d.setColor(color); d.setCornerRadius(dp(14));
        if (stroke != 0) d.setStroke(dp(2), stroke); return d;
    }
    private void focusable(View tile, final boolean hero) {
        tile.setFocusable(true); tile.setClickable(true);
        tile.setBackground(background(hero ? 0xd9382a78 : 0xd9171938, 0x444f5287));
        tile.setOnFocusChangeListener((v, focused) -> {
            v.setBackground(background(focused ? 0xf0443190 : (hero ? 0xd9382a78 : 0xd9171938), focused ? 0xffbbc1ff : 0x444f5287));
            v.animate().scaleX(focused ? 1.025f : 1f).scaleY(focused ? 1.025f : 1f).setDuration(120).start();
            v.setElevation(focused ? dp(8) : 0);
        });
    }
    private static final class App {
        final String pkg, label;
        final Drawable icon;
        final Intent launch;

        App(PackageManager pm, ResolveInfo info, String category) {
            pkg = info.activityInfo.packageName;
            label = info.loadLabel(pm).toString();
            icon = info.loadIcon(pm);
            launch = new Intent(Intent.ACTION_MAIN).addCategory(category)
                    .setClassName(pkg, info.activityInfo.name);
        }
    }
    private void open(Intent intent) {
        try {
            startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        } catch (RuntimeException e) {
            Toast.makeText(this, "This app isn't available.", Toast.LENGTH_SHORT).show();
            refresh();
        }
    }
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().getDecorView().setSystemUiVisibility(5894);
        FrameLayout root = new FrameLayout(this);
        ImageView backdrop = new ImageView(this);
        try (InputStream wallpaper = getAssets().open("tv-wallpaper.png")) {
            backdrop.setImageDrawable(Drawable.createFromStream(wallpaper, null));
        }
        catch (java.io.IOException e) { backdrop.setBackgroundColor(0xff06071b); }
        backdrop.setScaleType(ImageView.ScaleType.CENTER_CROP);
        root.addView(backdrop, new FrameLayout.LayoutParams(-1, -1));
        LinearLayout content = new LinearLayout(this); content.setOrientation(LinearLayout.VERTICAL);
        content.setClipChildren(false); content.setClipToPadding(false);
        content.setPadding(dp(56), dp(32), dp(56), dp(46));
        root.addView(content, new FrameLayout.LayoutParams(-1, -1));

        LinearLayout header = new LinearLayout(this); header.setGravity(Gravity.CENTER_VERTICAL);
        TextView home = text("HOME", 13, 0xffb0b2d6); home.setLetterSpacing(0.20f);
        header.addView(home, new LinearLayout.LayoutParams(0, dp(30), 1));
        clock = text("", 15, 0xffe7e8fa); header.addView(clock);
        content.addView(header);
        TextView title = text("Movie night starts here.", 32, Color.WHITE);
        title.setTypeface(Typeface.create("sans-serif", Typeface.BOLD));
        LinearLayout.LayoutParams titleParams = new LinearLayout.LayoutParams(-1, -2);
        titleParams.topMargin = dp(33); content.addView(title, titleParams);
        TextView hint = text("Movies and series, ready for the big screen.", 15, 0xffb2b7d8);
        LinearLayout.LayoutParams hintParams = new LinearLayout.LayoutParams(-1, -2);
        hintParams.topMargin = dp(8); content.addView(hint, hintParams);

        LinearLayout actions = new LinearLayout(this);
        actions.setGravity(Gravity.CENTER_VERTICAL);
        actions.setClipChildren(false);
        LinearLayout.LayoutParams actionParams = new LinearLayout.LayoutParams(-1, dp(96));
        actionParams.topMargin = dp(23);
        content.addView(actions, actionParams);
        LinearLayout hero = new LinearLayout(this); hero.setGravity(Gravity.CENTER_VERTICAL);
        hero.setPadding(dp(25), dp(13), dp(24), dp(13));
        logo = new ImageView(this);
        hero.addView(logo, new LinearLayout.LayoutParams(dp(59), dp(59)));
        play = text("", 23, Color.WHITE); play.setTypeface(null, Typeface.BOLD);
        play.setSingleLine(true); play.setEllipsize(TextUtils.TruncateAt.END);
        LinearLayout.LayoutParams pp = new LinearLayout.LayoutParams(0, -2, 1);
        pp.leftMargin = dp(18); hero.addView(play, pp);
        focusable(hero, true);
        primary = hero;
        primary.setId(View.generateViewId());
        primary.setOnLongClickListener(v -> { showPicker(); return true; });
        actions.addView(hero, new LinearLayout.LayoutParams(dp(395), dp(94)));

        change = text("Change app", 16, Color.WHITE);
        change.setGravity(Gravity.CENTER);
        focusable(change, false);
        change.setOnClickListener(v -> showPicker());
        LinearLayout.LayoutParams cp = new LinearLayout.LayoutParams(dp(152), dp(60));
        cp.leftMargin = dp(20);
        actions.addView(change, cp);
        TextView appLabel = text("Apps & settings", 14, 0xffbec2e0);
        LinearLayout.LayoutParams ap = new LinearLayout.LayoutParams(-1, -2); ap.topMargin = dp(28); ap.bottomMargin = dp(13);
        content.addView(appLabel, ap);
        HorizontalScrollView scroll = new HorizontalScrollView(this);
        scroll.setFocusable(false); scroll.setHorizontalScrollBarEnabled(false);
        scroll.setClipToPadding(false); scroll.setClipChildren(false);
        apps = new LinearLayout(this); apps.setGravity(Gravity.CENTER_VERTICAL); apps.setPadding(dp(5), dp(5), dp(8), dp(7));
        scroll.addView(apps); content.addView(scroll, new LinearLayout.LayoutParams(-1, dp(78)));
        setContentView(root);
    }
    private void findApps() {
        PackageManager pm = getPackageManager();
        Map<String, App> found = new TreeMap<>();
        for (String category : new String[]{Intent.CATEGORY_LEANBACK_LAUNCHER, Intent.CATEGORY_LAUNCHER}) {
            Intent query = new Intent(Intent.ACTION_MAIN).addCategory(category);
            for (ResolveInfo info : pm.queryIntentActivities(query, 0)) {
                ActivityInfo activity = info.activityInfo;
                String pkg = activity.packageName;
                if (!activity.exported || found.containsKey(pkg) || pkg.equals(getPackageName())
                        || pkg.equals("com.android.tv.settings") || pkg.equals("org.lineageos.tv.launcher")) continue;
                if (activity.permission != null && checkSelfPermission(activity.permission)
                        != PackageManager.PERMISSION_GRANTED) continue;
                found.put(pkg, new App(pm, info, category));
            }
        }
        List<App> ordered = new ArrayList<>(found.values());
        ordered.sort(Comparator.comparingInt((App a) -> MainApp.priority(a.pkg))
                .thenComparing(a -> a.label, String.CASE_INSENSITIVE_ORDER));
        available.clear();
        for (App app : ordered) available.put(app.pkg, app);
    }
    private App selected() {
        String saved = getPreferences(MODE_PRIVATE).getString(MAIN_PACKAGE, null);
        return available.get(MainApp.select(saved, available.keySet()));
    }
    private void refresh() {
        if (picker != null) picker.dismiss();
        findApps();
        App main = selected();
        String action = main == null ? "Choose app" : "Open " + main.label;
        logo.setImageDrawable(main == null ? getApplicationInfo().loadIcon(getPackageManager()) : main.icon);
        play.setText(action + "  \u203a");
        primary.setContentDescription(action);
        primary.setOnClickListener(v -> { if (main == null) showPicker(); else open(main.launch); });
        change.setVisibility(main == null ? View.GONE : View.VISIBLE);

        View focused = getCurrentFocus();
        Object restore = focused == null ? null : focused.getTag();
        apps.removeAllViews();
        View settings = addApp("Settings", getDrawable(android.R.drawable.ic_menu_preferences),
                new Intent(Settings.ACTION_SETTINGS), Settings.ACTION_SETTINGS);
        primary.setNextFocusDownId(settings.getId());
        for (App app : available.values()) {
            if (app != main) addApp(app.label, app.icon, app.launch, app.pkg);
        }
        View target = restore == null ? null : apps.findViewWithTag(restore);
        if (target != null) target.requestFocus();
        else if (!change.hasFocus()) primary.requestFocus();
    }
    private LinearLayout appTile(String label, Drawable icon) {
        LinearLayout tile = new LinearLayout(this); tile.setGravity(Gravity.CENTER_VERTICAL); tile.setPadding(dp(17), dp(10), dp(18), dp(10));
        ImageView image = new ImageView(this); image.setImageDrawable(icon); tile.addView(image, new LinearLayout.LayoutParams(dp(30), dp(30)));
        TextView name = text(label, 15, Color.WHITE); name.setSingleLine(true);
        name.setMaxWidth(dp(232)); name.setEllipsize(TextUtils.TruncateAt.END);
        LinearLayout.LayoutParams np = new LinearLayout.LayoutParams(-2, -2); np.leftMargin = dp(12); tile.addView(name, np);
        focusable(tile, false); tile.setContentDescription(label);
        return tile;
    }
    private View addApp(String label, Drawable icon, Intent launch, String tag) {
        View tile = appTile(label, icon);
        tile.setId(View.generateViewId()); tile.setTag(tag);
        tile.setNextFocusUpId(primary.getId());
        tile.setOnClickListener(v -> open(launch));
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(-2, dp(60)); p.rightMargin = dp(16); apps.addView(tile, p);
        return tile;
    }
    private void showPicker() {
        if (picker != null) return;
        if (available.isEmpty()) {
            Toast.makeText(this, "No apps available yet.", Toast.LENGTH_SHORT).show();
            return;
        }
        Dialog dialog = new Dialog(this, android.R.style.Theme_Material_Dialog_NoActionBar);
        dialog.getWindow().setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setBackground(background(0xff10132c, 0x664f5287));
        panel.setPadding(dp(16), dp(20), dp(16), dp(10));
        TextView title = text("Choose main app", 20, Color.WHITE);
        title.setTypeface(null, Typeface.BOLD);
        title.setPadding(dp(10), 0, 0, dp(10));
        panel.addView(title);
        ScrollView scroll = new ScrollView(this);
        scroll.setFocusable(false);
        LinearLayout choices = new LinearLayout(this);
        choices.setOrientation(LinearLayout.VERTICAL);
        choices.setClipToPadding(false);
        choices.setPadding(dp(8), dp(6), dp(8), dp(6));
        scroll.addView(choices);
        panel.addView(scroll, new LinearLayout.LayoutParams(-1, -2));
        App current = selected();
        View initial = null;
        for (App app : available.values()) {
            Drawable.ConstantState state = app.icon == null ? null : app.icon.getConstantState();
            LinearLayout option = appTile(app.label, state == null ? app.icon : state.newDrawable(getResources()));
            if (app == current) {
                initial = option;
                TextView check = text("\u2713", 19, Color.WHITE);
                check.setGravity(Gravity.END);
                option.addView(check, new LinearLayout.LayoutParams(0, -2, 1));
                option.setContentDescription(app.label + ", current main app");
            }
            option.setOnClickListener(v -> {
                getPreferences(MODE_PRIVATE).edit().putString(MAIN_PACKAGE, app.pkg).apply();
                refresh();
                primary.requestFocus();
            });
            LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(-1, dp(54));
            p.bottomMargin = dp(10);
            choices.addView(option, p);
        }
        dialog.setContentView(panel);
        dialog.getWindow().setLayout(dp(410), -2);
        dialog.setOnDismissListener(d -> { if (picker == dialog) picker = null; });
        picker = dialog;
        dialog.show();
        (initial != null ? initial : choices.getChildAt(0)).requestFocus();
    }
    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (picker != null) picker.dismiss();
        primary.requestFocus();
    }
    @Override protected void onResume() {
        super.onResume(); getWindow().getDecorView().setSystemUiVisibility(5894);
        IntentFilter filter = new IntentFilter();
        filter.addAction(Intent.ACTION_PACKAGE_ADDED);
        filter.addAction(Intent.ACTION_PACKAGE_REMOVED);
        filter.addAction(Intent.ACTION_PACKAGE_CHANGED);
        filter.addDataScheme("package");
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(packages, filter, RECEIVER_NOT_EXPORTED);
        else registerReceiver(packages, filter);
        refresh(); handler.removeCallbacks(tick); tick.run();
    }
    @Override protected void onPause() {
        unregisterReceiver(packages);
        if (picker != null) picker.dismiss();
        handler.removeCallbacks(tick);
        super.onPause();
    }
    @Override public void onBackPressed() { primary.requestFocus(); }
}
