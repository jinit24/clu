def match(routes, path):
    # Bug: wildcards ignored; exact only.
    for pattern, name in routes:
        if pattern == path:
            return name
    return None
