/* SPDX-License-Identifier: MIT */
package local.stremiobox.home;

import java.util.Set;

/** Resolve the main tile from available launcher entries without overwriting a missing choice. */
final class MainApp {
    private static final String NUVIO = "com.nuvio.tv";
    private static final String STREMIO = "com.stremio.one";

    private MainApp() {}

    static String select(String saved, Set<String> available) {
        if (saved != null && available.contains(saved)) return saved;
        if (available.contains(NUVIO)) return NUVIO;
        if (available.contains(STREMIO)) return STREMIO;
        // Never silently switch the play button to a store or an unrelated app.
        return null;
    }

    static int priority(String pkg) {
        if (NUVIO.equals(pkg)) return 0;
        if (STREMIO.equals(pkg)) return 1;
        return 2;
    }
}
