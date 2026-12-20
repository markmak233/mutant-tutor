import java.util.Scanner;

// The oracle observes one peak after each input, including the first.
class Driver {
    public static void main(String[] args) {
        Scanner readings = new Scanner(System.in);
        Student station = new Student();
        while (readings.hasNextInt()) {
            station.record(readings.nextInt());
            System.out.println(station.peak());
        }
    }
}
