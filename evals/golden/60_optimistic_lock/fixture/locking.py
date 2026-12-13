class Conflict(Exception):
    pass

def update(row, expected_version, **fields):
    row.update(fields)
    row["version"] = expected_version + 1
    return row
