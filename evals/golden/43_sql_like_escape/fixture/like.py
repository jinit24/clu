def like_match(value, pattern):
    # Naive: treat % as python regex .* without escapes.
    import re
    rx = "^" + pattern.replace("%", ".*").replace("_", ".") + "$"
    return re.match(rx, value) is not None
