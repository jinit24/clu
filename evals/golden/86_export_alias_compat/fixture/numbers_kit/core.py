def parse_int(text):
    # Bug: digit-only check rejects underscores
    if not text.isdigit():
        raise ValueError(f"invalid int: {text!r}")
    return int(text)
