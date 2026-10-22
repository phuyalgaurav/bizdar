"""Native PostgreSQL client invocation without putting credentials in command arguments."""

import os
import re
import selectors
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from psycopg.conninfo import conninfo_to_dict


@dataclass(frozen=True)
class PgTools:
    directory: Path
    timeout: int = 900

    def check(self, server_version: int):
        for name in ("pg_dump", "pg_restore"):
            result = subprocess.run(
                [str(self.directory / name), "--version"],
                capture_output=True,
                timeout=5,
                check=True,
                text=True,
            )
            match = re.search(r"PostgreSQL\) (\d+)\.", result.stdout)
            if not match or int(match[1]) != server_version // 10000:
                raise ValueError("PostgreSQL recovery clients must match the server major version")

    def _environment(self, dsn, folder):
        values = conninfo_to_dict(dsn)
        supported = {
            "host",
            "hostaddr",
            "port",
            "dbname",
            "user",
            "password",
            "options",
            "sslmode",
            "sslrootcert",
            "sslcert",
            "sslkey",
            "sslpassword",
            "gssencmode",
            "channel_binding",
            "application_name",
            "connect_timeout",
        }
        if set(values) - supported:
            raise ValueError("unsupported recovery connection options")
        environment = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
        for name, value in values.items():
            if name not in {"password", "sslpassword"}:
                key = {"dbname": "PGDATABASE"}.get(name, "PG" + name.upper())
                environment[key] = value
        # Only a private short-lived passfile carries the database password.
        if "password" in values:

            def escaped(value):
                if "\n" in value or "\r" in value:
                    raise ValueError("invalid recovery connection credential")
                return value.replace("\\", "\\\\").replace(":", "\\:")

            password_file = folder / "pgpass"
            password_file.touch(mode=0o600, exist_ok=False)
            password_file.write_text(
                ":".join(
                    escaped(values.get(k, "*"))
                    for k in ("host", "port", "dbname", "user", "password")
                )
                + "\n"
            )
            environment["PGPASSFILE"] = str(password_file)
        if "sslpassword" in values:
            raise ValueError("encrypted SSL client keys require an external recovery service setup")
        environment["PGCONNECT_TIMEOUT"] = "5"
        return environment

    def dump(self, dsn, schema, snapshot, target, *, max_bytes):
        if not re.fullmatch(r"[a-z_][a-z0-9_]*", schema):
            raise ValueError("unsupported application schema name")
        with tempfile.TemporaryDirectory(prefix=".pg-client-", dir=target.parent) as temporary:
            environment = self._environment(dsn, Path(temporary))
            command = [
                str(self.directory / "pg_dump"),
                "--format=custom",
                "--no-owner",
                "--no-privileges",
                "--schema=" + schema,
                "--snapshot=" + snapshot,
            ]
            process = subprocess.Popen(
                command, env=environment, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
            )
            deadline, count = time.monotonic() + self.timeout, 0
            try:
                with target.open("xb") as output, selectors.DefaultSelector() as selector:
                    target.chmod(0o600)
                    selector.register(process.stdout, selectors.EVENT_READ)
                    while True:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise TimeoutError("PostgreSQL dump deadline exceeded")
                        if not selector.select(min(remaining, 1)):
                            continue
                        block = os.read(process.stdout.fileno(), 65536)
                        if not block:
                            break
                        count += len(block)
                        if count > max_bytes:
                            raise ValueError("PostgreSQL dump exceeds recovery byte limit")
                        output.write(block)
                    output.flush()
                    os.fsync(output.fileno())
                if process.wait(timeout=max(0.01, deadline - time.monotonic())):
                    raise RuntimeError(
                        "PostgreSQL dump failed; credentials and raw output withheld"
                    )
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                process.stdout.close()

    def restore(self, dsn, dump):
        with tempfile.TemporaryDirectory(prefix=".pg-client-", dir=dump.parent) as temporary:
            environment = self._environment(dsn, Path(temporary))
            database = conninfo_to_dict(dsn).get("dbname")
            if not database or not re.fullmatch(r"[a-z_][a-z0-9_]*", database):
                raise ValueError("restore requires a simple explicit target database name")
            result = subprocess.run(
                [
                    str(self.directory / "pg_restore"),
                    "--exit-on-error",
                    "--single-transaction",
                    "--no-owner",
                    "--no-privileges",
                    "--dbname=" + database,
                    str(dump),
                ],
                env=environment,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=self.timeout,
            )
            if result.returncode:
                raise RuntimeError("PostgreSQL restore failed; target remains quarantined")
