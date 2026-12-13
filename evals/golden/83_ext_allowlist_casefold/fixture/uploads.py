from pathlib import Path

def allowed(filename, exts):
    # Bug: case-sensitive suffix check
    if not filename or "." not in filename:
        return False
    suf = Path(filename).suffix
    return suf in exts
