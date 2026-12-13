def apply_middleware(handler, middleware):
    # Bug: wraps in list order, so request hits the last middleware first.
    wrapped = handler
    for mw in middleware:
        wrapped = mw(wrapped)
    return wrapped
