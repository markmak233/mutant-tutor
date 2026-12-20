import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.assertEquals;

// Exercise the public behaviour without depending on the student's field names.
class Checks {
    @Test void firstNegative() {
        Student station = new Student();
        station.record(-1000);
        assertEquals(-1000, station.peak());
    }

    @Test void fallThenRise() {
        Student station = new Student();
        station.record(-4);
        station.record(-8);
        assertEquals(-4, station.peak());
        station.record(2);
        assertEquals(2, station.peak());
    }

    @Test void separateStations() {
        Student first = new Student();
        Student second = new Student();
        first.record(10);
        second.record(4);
        assertEquals(4, second.peak());
        assertEquals(10, first.peak());
    }
}
