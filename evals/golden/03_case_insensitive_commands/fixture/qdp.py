import re

_CMD = re.compile(r"^READ SERR(\s+\d+)+$")

def parse_command(line):
    line = line.strip()
    if not _CMD.match(line):
        raise ValueError(f"bad command: {line}")
    parts = line.split()
    return {"cmd": "READ SERR", "cols": [int(x) for x in parts[2:]]}
