def hunk_header(old_start, old_count, new_start, new_count):
    return f"@@ -{old_start},{old_count} +{new_start},{new_count} @@"
