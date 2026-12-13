# Endpoint routing

`app.router.resolve(path)` returns `(route_name, params)` for a registered path.
Routes use `{name}` path placeholders. `app.router.parse_endpoint(path)` is an
internal helper; the package currently documents `resolve` as the public API.
