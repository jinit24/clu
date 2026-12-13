def call_with_retry(fn, retries=2):
    # Bug: loops retries+1 times unconditionally, returning last result.
    last = None
    for _ in range(retries + 1):
        last = fn()
    return last
