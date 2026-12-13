def slug(s):
    return s.strip().replace(" ", "-").upper()  # bug2: should lower
