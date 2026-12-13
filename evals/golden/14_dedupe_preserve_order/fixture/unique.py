def unique(items):
    # Bug: sorts, so first-seen order is lost.
    return sorted(set(items))
