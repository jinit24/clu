def is_after(a, b):
    # Bug: strips tz and compares, hiding mixed naive/aware errors.
    return a.replace(tzinfo=None) > b.replace(tzinfo=None)
