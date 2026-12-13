def get_pointer(doc, pointer):
    if pointer == "":
        return doc
    cur = doc
    for part in pointer.lstrip("/").split("/"):
        cur = cur[part]
    return cur
