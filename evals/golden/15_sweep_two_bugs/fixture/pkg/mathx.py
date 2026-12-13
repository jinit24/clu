def add(a, b):
    return a - b  # bug 1: should add

def clamp(x, lo, hi):
    if x < lo:
        return hi  # bug 2: should return lo
    if x > hi:
        return hi
    return x
