def parse_endpoint(path):
    """Parse a URL path into its route template and ordered parameters."""
    parts = path.strip("/").split("/") if path.strip("/") else []
    names = []
    template = []
    for part in parts:
        if part.isdigit():
            name = "id" if not names else f"id{len(names) + 1}"
            names.append((name, part))
            template.append("{" + name + "}")
        else:
            template.append(part)
    return "/" + "/".join(template), dict(names)


def resolve(path):
    """Resolve a path to the normalized route and parameter mapping."""
    return parse_endpoint(path)
