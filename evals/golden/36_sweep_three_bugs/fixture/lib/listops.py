def chunk(xs, n):
    return [xs[i:i+n] for i in range(0, len(xs), n)] if n else []  # bug3: n<=0 should raise
