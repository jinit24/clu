from generated.metrics_catalog import DEFAULT_TIMEOUT_MS

def request(timeout_ms=None):
    ms = DEFAULT_TIMEOUT_MS if timeout_ms is None else timeout_ms
    return {"timeout_ms": ms}
