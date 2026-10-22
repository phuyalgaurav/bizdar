"""Explicit backup, hold-journal and quarantined restore commands."""

import json
import os

from bizdar.platform.services import _private_file, service_environment
from bizdar.recovery.journal import export_journal, replay_journal
from bizdar.recovery.postgres import PgTools
from bizdar.recovery.sealed import initialize_key, read_key
from bizdar.recovery.snapshots import Limits, create_backup, restore_backup


def run(args, root):
    action = args.recovery_action
    if action == "init-key":
        initialize_key(args.key_file)
        return {"initialized": True, "key_file": str(args.key_file)}
    key = read_key(args.key_file)
    limits = Limits(max_bytes=args.max_bytes)
    if action in {"backup", "journal"}:
        dsn = (
            service_environment(root)["BIZDAR_DATABASE_URL"]
            if args.local
            else os.environ.get("BIZDAR_DATABASE_URL")
        )
        if not dsn:
            raise ValueError("explicit source database configuration required")
        if action == "backup":
            return create_backup(
                dsn, args.artifacts, args.output, key, PgTools(args.pg_bin), limits=limits
            )
        return export_journal(dsn, args.output, key, limits=limits)
    dsn = os.environ.get("BIZDAR_RESTORE_DATABASE_URL")
    if not dsn:
        raise ValueError("explicit BIZDAR_RESTORE_DATABASE_URL required")
    if action == "restore":
        if args.receipt.exists() or args.receipt.is_symlink():
            raise FileExistsError("restore receipt must use a new generation path")
        result = restore_backup(
            args.input, dsn, args.artifacts, key, PgTools(args.pg_bin), limits=limits
        )
        fd = os.open(args.receipt, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as stream:
            json.dump(result, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        return {"verified": True, "quarantined": True, "receipt": str(args.receipt)}
    receipt = json.loads(_private_file(args.receipt))
    return replay_journal(
        args.input,
        dsn,
        args.artifacts,
        key,
        restore_receipt=receipt,
        expected_sha256=args.expected_sha256,
        limits=limits,
    )
