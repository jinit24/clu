def apply_percent(cents, percent):
    # Bug 2: adds percent instead of discounting
    return cents + int(cents * percent / 100)
