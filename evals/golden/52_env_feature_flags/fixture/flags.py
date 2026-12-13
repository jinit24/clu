def flags_from_env(environ):
    out = {}
    for k, v in environ.items():
        if k.startswith("FF_"):
            out[k[3:].lower()] = bool(v)
    return out
