/* Mutant: Use the latest reading, a fall erases the earlier peak. */
class Student {
    // Start below every possible reading, including a negative first one.
    private int best = Integer.MIN_VALUE;

    void record(int value) {
        // Keep the earlier peak when the new reading is lower.
        {
            best = value;
        }
    }

    int peak() {
        return best;
    }
}
