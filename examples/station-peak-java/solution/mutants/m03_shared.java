/* Mutant: Share a field, independent stations affect each other. */
class Student {
    // Start below every possible reading, including a negative first one.
    private static int best = Integer.MIN_VALUE;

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
