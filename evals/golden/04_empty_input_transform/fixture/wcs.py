def transform(xs, ys):
    if len(xs) != len(ys):
        raise ValueError("length mismatch")
    # Bug: assumes at least one point.
    scale = max(xs)  # crashes on empty
    return [x / scale for x in xs], [y / scale for y in ys]
