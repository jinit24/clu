The library should expose `parse_endpoint` as a supported top-level import:

```python
from app import parse_endpoint
```

Keep existing imports working. The helper parses a URL path into the route
name and ordered parameter mapping, following the existing route resolver's
rules. Add and document the public export without duplicating or changing the
resolver's behavior. Do not edit tests.

Trace the implementation, package exports, callers, and docs before editing.
Run the tests and report what you verified.
