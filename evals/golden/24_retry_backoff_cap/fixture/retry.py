def next_delay(attempt, base=0.5, factor=2.0, cap=8.0):
    return base * factor * attempt
