def normalize(text):
    # Bug: only strips; no collapse, no NFC
    return text.strip()
