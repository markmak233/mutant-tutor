// Runs a RecentReadings on commands read from standard input: the capacity first, then any
// of `add N`, `size`, `at N` and `average`, and prints what each of the last three gives, one
// line each (`out of range` when at throws). Given with the exercise: do not change it.
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <string>

#include "student.h"

int main() {
    int capacity;
    if (!(std::cin >> capacity) || capacity < 1) {
        std::cerr << "driver: expected a capacity of at least 1\n";
        return 2;
    }
    RecentReadings recent(capacity);
    std::cout << std::fixed << std::setprecision(2);
    std::string command;
    while (std::cin >> command) {
        int number = 0;
        if ((command == "add" || command == "at") && !(std::cin >> number)) {
            std::cerr << "driver: " << command << " needs a number\n";
            return 2;
        }
        if (command == "add") {
            recent.add(number);
        } else if (command == "size") {
            std::cout << recent.size() << "\n";
        } else if (command == "at") {
            try {
                std::cout << recent.at(number) << "\n";
            } catch (const std::out_of_range&) {
                std::cout << "out of range\n";
            }
        } else if (command == "average") {
            std::cout << recent.average() << "\n";
        } else {
            std::cerr << "driver: unknown command " << command << "\n";
            return 2;
        }
    }
    return 0;
}
