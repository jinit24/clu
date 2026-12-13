import argparse
import json
import sys

def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    p = argparse.ArgumentParser()
    p.add_argument("--value", type=int, default=0)
    p.add_argument("--verbose", action="store_true")
    # Bug: --format not implemented
    args = p.parse_args(argv)
    if args.verbose:
        print(f"value={args.value}")
        return 0
    print(args.value)
    return 0
