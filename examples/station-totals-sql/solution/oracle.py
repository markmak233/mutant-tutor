"""Accumulate every known value, starting each listed station at zero."""


def totals(rows):
    result = {station: 0 for station, in rows["stations"]}
    for station, amount in rows["readings"]:
        if amount is not None:
            result[station] += amount
    return sorted(result.items())
