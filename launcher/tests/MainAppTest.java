/* SPDX-License-Identifier: MIT */
package local.stremiobox.home;

import java.util.Arrays;
import java.util.Comparator;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Objects;

/** Host tests. No Android device or SDK required. */
public final class MainAppTest {
    private static final String NUVIO = "com.nuvio.tv";
    private static final String STREMIO = "com.stremio.one";
    private static final String OTHER = "example.tv";

    private static void expect(String expected, String saved, String... installed) {
        String actual = MainApp.select(saved, new LinkedHashSet<>(Arrays.asList(installed)));
        if (!Objects.equals(expected, actual)) {
            throw new AssertionError("saved=" + saved + ", installed=" + Arrays.toString(installed)
                    + ", expected=" + expected + ", got=" + actual);
        }
    }

    public static void main(String[] args) {
        // A fresh boot may precede the system's app installation service.
        expect(null, null);
        expect(null, null, OTHER);
        expect(STREMIO, null, OTHER, STREMIO);
        expect(NUVIO, null, OTHER, STREMIO, NUVIO);
        expect(NUVIO, null, NUVIO);

        // An explicit choice wins, even when Nuvio is installed afterwards.
        expect(STREMIO, STREMIO, NUVIO, STREMIO);
        expect(OTHER, OTHER, STREMIO, NUVIO, OTHER);

        // Updates and reinstalls can temporarily remove a package from queries.
        expect(STREMIO, NUVIO, STREMIO, OTHER);
        expect(NUVIO, OTHER, STREMIO, NUVIO);
        expect(null, STREMIO, OTHER);
        expect(OTHER, OTHER, OTHER, NUVIO, STREMIO);

        List<String> menu = Arrays.asList(OTHER, STREMIO, NUVIO);
        menu.sort(Comparator.comparingInt(MainApp::priority));
        if (!menu.equals(Arrays.asList(NUVIO, STREMIO, OTHER))) throw new AssertionError(menu);
        System.out.println("Main app selection and menu priority passed");
    }
}
