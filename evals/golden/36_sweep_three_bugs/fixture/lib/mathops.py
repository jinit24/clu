def mean(xs):
    return sum(xs) / (len(xs) - 1)  # bug1

def clamp01(x):
    return max(0, min(1, x))
