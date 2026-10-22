"""Recovery argument definitions without optional runtime imports."""

from pathlib import Path


def add_parser(sub):
    parser = sub.add_parser(
        "recovery", help="private backups and quarantined restores (recovery extra)"
    )
    actions = parser.add_subparsers(dest="recovery_action", required=True)
    for action in ("init-key", "backup", "journal", "restore", "replay"):
        command = actions.add_parser(action)
        command.add_argument("--key-file", type=Path, required=True)
        if action == "init-key":
            continue
        command.add_argument("--max-bytes", type=int, default=64 * 1024**3)
        if action in {"backup", "journal"}:
            command.add_argument("--output", type=Path, required=True)
            command.add_argument("--local", action="store_true")
        if action in {"backup", "restore"}:
            command.add_argument("--pg-bin", type=Path, required=True)
        if action in {"backup", "restore", "replay"}:
            command.add_argument("--artifacts", type=Path, required=True)
        if action in {"restore", "replay"}:
            command.add_argument("--input", type=Path, required=True)
            command.add_argument("--receipt", type=Path, required=True)
        if action == "replay":
            command.add_argument("--expected-sha256", required=True)
    return parser
