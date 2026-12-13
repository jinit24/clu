import argparse

from .commands import inventory_command


def build_parser():
    parser = argparse.ArgumentParser(prog="inventory")
    subcommands = parser.add_subparsers(dest="command", required=True)
    inventory = subcommands.add_parser("inventory")
    inventory.add_argument("--page", type=int, default=1)
    return parser


def main(argv=None, transport=None):
    args = build_parser().parse_args(argv)
    if args.command == "inventory":
        return inventory_command(args, transport)
