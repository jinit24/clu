def load_config(text):
    # Values true/false/yes/no should become bools (case-insensitive).
    cfg = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        k, v = line.split("=", 1)
        cfg[k.strip()] = v.strip()  # bug: missing bool coerce
    return cfg
