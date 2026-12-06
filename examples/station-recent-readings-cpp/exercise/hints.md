# Hints

## Useful functions

The examples use different data from the exercise, so they show the tool, not the answer.

### `new[]` in the initialiser list, `delete[]` in the destructor
```cpp
Climbs::Climbs(int count) : count_(count), values_(new int[count]) {}

Climbs::~Climbs() {
    delete[] values_;
}
```

### `throw std::out_of_range("...")`: leave the function with an error
```cpp
#include <stdexcept>

int Climbs::get(int position) const {
    if (position < 0 || position >= count_) {
        throw std::out_of_range("no such climb");
    }
    return values_[position];
}
```

## Hint 1
Keep the readings in use at the front of the array, oldest first: `values_[0]` is the oldest
and `values_[size_ - 1]` the newest. Then `at(position)` is one array read after a check.

## Hint 2
`add` has two cases. With room left, the reading goes to `values_[size_]`. When full, room is
made first: each reading moves one place towards the front, which drops the oldest.

## Hint 3
When full, copy `values_[i]` to `values_[i - 1]` for `i` from 1 up, and take one off `size_`,
before writing the new reading at `values_[size_]`: writing first would be at
`values_[capacity_]`, outside the array. For `average`, add up the readings in use and divide
as `static_cast<double>(total) / size_`, after checking that `size_` is not 0.
