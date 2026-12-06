// Reference: one record per station in a vector, sorted by name before printing.
#include <algorithm>
#include <iomanip>
#include <iostream>
#include <string>
#include <vector>

struct Station {
    std::string name;
    int days;
    int total;
    int wettest;
};

int main() {
    std::vector<Station> stations;
    std::string name;
    while (std::cin >> name) {
        int mm;
        if (!(std::cin >> mm) || mm < 0) {
            std::cerr << "invalid input\n";
            return 1;
        }
        bool known = false;
        for (Station& station : stations) {
            if (station.name == name) {
                station.days++;
                station.total += mm;
                station.wettest = std::max(station.wettest, mm);
                known = true;
            }
        }
        if (!known) {
            stations.push_back({name, 1, mm, mm});
        }
    }
    // Nothing was printed before this point, so invalid input leaves standard output empty.
    std::sort(stations.begin(), stations.end(),
              [](const Station& a, const Station& b) { return a.name < b.name; });
    std::cout << std::fixed << std::setprecision(1);
    for (const Station& station : stations) {
        double mean = static_cast<double>(station.total) / station.days;
        std::cout << station.name << " " << station.wettest << " " << mean << "\n";
    }
    return 0;
}
