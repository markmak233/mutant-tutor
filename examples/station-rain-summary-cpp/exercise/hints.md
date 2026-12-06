# Hints

## Useful functions

The examples use different data from the exercise, so they show the tool, not the answer.

### `std::cin >> word >> number`: false when a value is missing or is not a number
```cpp
std::string word;
int number;
if (!(std::cin >> word >> number)) {
    // the input ended, or what came next was not a whole number
}
```

### `std::fixed` and `std::setprecision(1)`: one decimal
```cpp
std::cout << std::fixed << std::setprecision(1) << 2.0 / 3 << "\n";   // 0.7
```

### `std::sort` with a rule: true when the first must come before the second
```cpp
std::sort(trails.begin(), trails.end(),
          [](const Trail& a, const Trail& b) { return a.climb < b.climb; });
```

## Hint 1
Nothing can be printed while reading: a later reading may be invalid, and the order of the
lines is by name. What has to be kept for each station until the input ends?

## Hint 2
Keep a struct per station (name, number of days, total, largest reading) in a vector. For
each pair, find the station's struct and change it through a reference, or add a new one.

## Hint 3
Read the name in the loop's condition and the reading inside the loop, so a name with no
reading after it is told from the end of the input. Sort the vector by name, then print each
mean as `static_cast<double>(total) / days` with `std::fixed` and `std::setprecision(1)`.
