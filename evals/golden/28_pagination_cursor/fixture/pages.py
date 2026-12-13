def paginate(items, cursor=0, limit=2):
    chunk = items[cursor:cursor + limit]
    nxt = cursor + limit + 1  # bug: +1 skips
    if nxt >= len(items):
        nxt = None
    return {"items": chunk, "next_cursor": nxt}
