def bump_changelog(text, version, date):
    return text + f"\n## [{version}] - {date}\n"
