// What student.cpp defines and driver.cpp uses. Given with the exercise: do not change it.
#ifndef STUDENT_H
#define STUDENT_H

// The most recent readings of a station, at most `capacity` of them, oldest first.
class RecentReadings {
public:
    explicit RecentReadings(int capacity);  // capacity is at least 1
    ~RecentReadings();
    // The object owns its array: a copy would delete it twice.
    RecentReadings(const RecentReadings&) = delete;
    RecentReadings& operator=(const RecentReadings&) = delete;

    void add(int reading);        // when full, the oldest reading is dropped first
    int size() const;             // how many readings are kept
    int at(int position) const;   // 0 is the oldest; throws std::out_of_range
    double average() const;       // of the kept readings; 0.0 when there is none

private:
    int capacity_;
    int size_;
    int* values_;  // capacity_ ints, made with new[]; values_[0 .. size_-1] are in use
};

#endif
