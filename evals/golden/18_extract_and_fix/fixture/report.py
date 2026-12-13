def summary(nums):
    if not nums:
        return {"avg": 0, "avg2": 0}
    a = sum(nums[:-1]) / max(len(nums[:-1]), 1)
    b = sum(nums[:-1]) / max(len(nums[:-1]), 1)
    return {"avg": a, "avg2": b}
