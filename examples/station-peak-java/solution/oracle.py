"""Independent specification using every prefix of the input."""


def peaks(values):
    return [str(max(values[:end])) for end in range(1, len(values) + 1)]
