"""Plain-Python specification of the program, for differential testing (validation rule 4),
written from the question alone: what it prints for an input, and its exit status.
"""

import re


def expected(text: str) -> tuple[int, str, str]:
    """(exit status, standard output, standard error) for the input `text`."""
    words = text.split()
    readings: dict[str, list[int]] = {}
    for position in range(0, len(words), 2):
        pair = words[position:position + 2]
        # A name with nothing after it, or a reading that is no whole number from 0 up.
        if len(pair) < 2 or not re.fullmatch(r"\d+", pair[1]):
            return 1, "", "invalid input\n"
        readings.setdefault(pair[0], []).append(int(pair[1]))
    lines = [f"{name} {max(values)} {sum(values) / len(values):.1f}\n"
             for name, values in sorted(readings.items())]
    return 0, "".join(lines), ""
