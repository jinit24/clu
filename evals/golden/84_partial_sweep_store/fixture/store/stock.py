def in_stock(available, requested):
    # Bug 3: off-by-one allows oversell when equal
    return available > requested
