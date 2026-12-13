def parse_ints(line):
    return [int(x) for x in line.split(",")]  # bug: empty tokens must raise ValueError
