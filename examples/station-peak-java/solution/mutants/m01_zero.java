/* Mutant: Zero as initial peak, negative readings disappear. */
class Student {
    // Start below every possible reading, including a negative first one.
    private int best = 0;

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
