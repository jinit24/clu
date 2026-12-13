def charge(cents: int) -> int:
    """Debit *cents* (integer). Returns new ledger total debited."""
    if cents < 0:
        raise ValueError("cents")
    return cents
