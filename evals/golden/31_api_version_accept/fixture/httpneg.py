def negotiate(accept_header, available):
    # Bug: ignores q and returns first available always.
    return available[0] if available else None
