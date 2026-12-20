/* One station owns its history. */
class Student {
    // Start below every possible reading, including a negative first one.
    private int best = Integer.MIN_VALUE;

    void record(int value) {
        // Keep the earlier peak when the new reading is lower.
        if (value > best) {
            best = value;
        }
    }

    int peak() {
        return best;
    }
}
