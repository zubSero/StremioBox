// SPDX-License-Identifier: MIT
/** Compare equally timed luma grids from the software and hardware decoders. */
final class Metrics {
    private static final int WIDTH = 96;

    private Metrics() {}

    // Use the empirical brightness distributions to account for different transfer curves.
    private static int[] brightnessMap(byte[] source, byte[] test) {
        int[] a = new int[256], b = new int[256], lookup = new int[256];
        for (int i = 0; i < source.length; i++) {
            a[source[i] & 255]++;
            b[test[i] & 255]++;
        }
        int j = 0, sourceCount = 0, testCount = 0;
        for (int i = 0; i < 256; i++) {
            int target = sourceCount + a[i] / 2;
            sourceCount += a[i];
            while (j < 255 && testCount + b[j] <= target) {
                testCount += b[j++];
            }
            lookup[i] = j;
        }
        return lookup;
    }

    static int longestStripe(byte[] source, byte[] test) {
        if (source.length != test.length || test.length % WIDTH != 0 || test.length < 7 * WIDTH) {
            throw new IllegalArgumentException("Invalid grid dimensions");
        }
        int[] lookup = brightnessMap(source, test);
        int height = test.length / WIDTH;
        int span = 0, longest = 0;
        for (int row = 3; row < height - 3; row++) {
            int differences = 0;
            for (int x = 0; x < WIDTH; x++) {
                int pos = row * WIDTH + x;
                int value = test[pos] & 255;
                // Tolerate a vertical offset of two samples in either direction.
                boolean close = false;
                for (int dy = -2; dy <= 2; dy++) {
                    int expected = lookup[source[pos + dy * WIDTH] & 255];
                    if (Math.abs(value - expected) < 24) {
                        close = true;
                        break;
                    }
                }
                if (!close && ++differences >= 8)
                    break;
            }
            span = differences >= 8 ? span + 1 : 0;
            longest = Math.max(longest, span);
        }
        return longest;
    }
}
