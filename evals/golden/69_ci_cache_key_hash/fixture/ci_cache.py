def cache_key(os_name, requirements_text):
    return f"{os_name}-pip-{len(requirements_text)}"
