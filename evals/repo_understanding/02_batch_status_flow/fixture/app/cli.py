import argparse
from pathlib import Path

from .batch import process_batch
from .queue import JobQueue


def build_parser():
    parser = argparse.ArgumentParser(prog="batch")
    subcommands = parser.add_subparsers(dest="command", required=True)
    batch = subcommands.add_parser("batch")
    batch.add_argument("file")
    return parser


def main(argv=None, dispatcher=None):
    args = build_parser().parse_args(argv)
    if args.command == "batch":
        jobs = [line.strip() for line in Path(args.file).read_text().splitlines() if line.strip()]
        queue = JobQueue(jobs)
        return process_batch(queue)
