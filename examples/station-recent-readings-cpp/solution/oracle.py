"""Plain-Python specification of RecentReadings, for differential testing (validation rule
4), written from the question alone: what the driver prints for a capacity and commands.
"""


def expected(capacity: int, commands: list[tuple[str, int]]) -> list[str]:
    """The lines printed for the commands, each ("add", N), ("at", N), ("size", 0) or
    ("average", 0)."""
    kept: list[int] = []
    lines = []
    for command, number in commands:
        if command == "add":
            kept = [*kept, number][-capacity:]
        elif command == "size":
            lines.append(str(len(kept)))
        elif command == "at":
            lines.append(str(kept[number]) if 0 <= number < len(kept) else "out of range")
        else:
            lines.append(f"{sum(kept) / len(kept) if kept else 0.0:.2f}")
    return lines
