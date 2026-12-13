def cors_origin(request_origin, allowed):
    # Bug: suffix / contains match allows lookalike origins.
    for a in allowed:
        if request_origin.endswith(a.replace("https://", "")) or a in request_origin:
            return request_origin
    return None
