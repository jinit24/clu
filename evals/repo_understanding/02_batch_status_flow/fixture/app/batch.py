from .dispatcher import dispatch


def process_batch(queue):
    results = []
    while queue.pending:
        job = queue.pop()
        outcome = dispatch(job)
        queue.complete(job)
        results.append(outcome)
    return results
