def take_all(items):
    # Bug: exclusive end drops the last element.
    return items[0:len(items) - 1] if items else []
