def parse_id(text):
    return int(text)  # bug: should reject negatives and leading zeros like "01"
