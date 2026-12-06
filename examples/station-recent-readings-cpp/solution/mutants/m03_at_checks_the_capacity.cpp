// Mutant: at accepts every position below the capacity, also where no reading is kept yet.
#include <stdexcept>

#include "student.h"

RecentReadings::RecentReadings(int capacity)
    : capacity_(capacity), size_(0), values_(new int[capacity]) {}

RecentReadings::~RecentReadings() {
    delete[] values_;
}

void RecentReadings::add(int reading) {
    if (size_ == capacity_) {
        // Full: every reading moves one place towards the front, over the oldest.
        for (int i = 1; i < size_; i++) {
            values_[i - 1] = values_[i];
        }
        size_--;
    }
    values_[size_] = reading;
    size_++;
}

int RecentReadings::size() const {
    return size_;
}

int RecentReadings::at(int position) const {
    if (position < 0 || position >= capacity_) {
        throw std::out_of_range("no reading at that position");
    }
    return values_[position];
}

double RecentReadings::average() const {
    if (size_ == 0) {
        return 0.0;
    }
    long total = 0;
    for (int i = 0; i < size_; i++) {
        total += values_[i];
    }
    return static_cast<double>(total) / size_;
}
