import re

def find_version(text):
    m = re.search(r"v(\d).(\d).(\d)", text)
    if not m:
        return None
    return tuple(int(x) for x in m.groups())
