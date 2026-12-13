def satisfies(version, selector):
    return version == selector.lstrip("^")
