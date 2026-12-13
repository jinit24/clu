class Obj:
    def __init__(self, mask=None):
        self.mask = mask

def merge_mask(left, right):
    if left.mask is None and right is not None:
        return list(right.mask)
    elif right is None:
        return list(left.mask)
    return [a or b for a, b in zip(left.mask, right.mask)]
