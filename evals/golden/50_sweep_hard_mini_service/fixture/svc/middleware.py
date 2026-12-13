def apply(middlewares, handler, request):
    # Bug: applies in reverse of registration order incorrectly for wrapping
    fn = handler
    for mw in middlewares:
        prev = fn
        fn = (lambda req, p=prev, m=mw: m(p, req))
    return fn(request)
