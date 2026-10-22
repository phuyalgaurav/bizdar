# Encrypted backups and quarantined recovery

This implements an actual PostgreSQL dump, verified reachable artifact archive,
restoration into an empty database, and replay of current suppression and
expiration/deletion holds. Restored data remains administrator-only. This does
not establish full personal-data erasure, a daily backup schedule, separate-device
reliability, or production-size recovery time.

## Prepare tools, private storage and key

Install matching-major PostgreSQL `pg_dump` and `pg_restore` clients. The test
runtime contains server binaries only. On the development Mac, Homebrew `libpq`
provides PostgreSQL 18 clients at `/opt/homebrew/opt/libpq/bin`; PostgreSQL 18.6
clients have been exercised against the pinned 18.3 servers. On another host,
supply its actual client directory through `--pg-bin` / `BIZDAR_PG_BIN`.

```sh
uv sync --locked --extra workbench --extra recovery
umask 077
mkdir -p data/recovery
chmod 700 data/recovery
uv run --extra recovery bizdar recovery init-key --key-file data/recovery/key
```

Key initialization is explicit, create-once and private. It preserves an existing
valid key and refuses insecure/placeholder files. The key never appears in CLI
output, database dumps, or command arguments. Keep an independently protected copy
of the key on existing separate storage: losing the key makes archives unreadable.
The local `data/recovery` example is pilot-only and cannot cover physical disk loss.
Select a private existing separate-device directory before claiming that protection.

Archives use AES-256-GCM with a separate HKDF-derived key and random 256-bit salt
per archive. Sequential chunk nonces, authenticated framing and an authenticated
end record reject tampering, reordering, truncation and appended bytes. Archives
publish atomically without overwriting an existing generation.

## Capture a generation and current hold journal

Choose new output names for every run. These examples use the generated local
administrator connection; omit `--local` only when `BIZDAR_DATABASE_URL` has been
set privately to an explicit source database.

```sh
uv run --extra recovery bizdar recovery backup --local \
  --key-file data/recovery/key --artifacts data/artifacts \
  --pg-bin /opt/homebrew/opt/libpq/bin \
  --output data/recovery/generation-001.sealed
uv run --extra recovery bizdar recovery journal --local \
  --key-file data/recovery/key --output data/recovery/holds-001.sealed
```

The backup uses one exported PostgreSQL repeatable-read snapshot for native
`pg_dump`, table counts/logical hashes and artifact references. It follows stored
job/feature/assessment references, verifies each content hash, and omits raw
captures whose registrations have all expired. Bytes still needed by structured
model/job records are retained. Missing or corrupt required files abort publication.
Concurrent later database commits do not enter that generation. This is an
administrator operation; runtime roles cannot dump private lease tokens.

Temporary plaintext dump/artifact/tar files stay in a private directory beside
the source artifact store, within the existing source-data boundary. Only encrypted
bytes are staged/published at the backup destination. Temporary files are removed
on normal success/failure; interrupted-process staging needs the cleanup procedure
below. Reserve space for approximately twice the selected clear data on the source
volume and one encrypted generation at the destination. The default archive limit
is 64 GiB, 100,000 files and 32 MiB per structured JSON object; `--max-bytes` can
lower the overall cap. Limits and subprocess deadlines fail closed.

The separately encrypted hold journal captures all current suppression scopes,
including durable inherited business exclusions, all-expired raw-capture hashes,
and deleted contact-route IDs. Its output includes a SHA-256 digest. Retain the
latest authoritative digest separately from an old backup. Computing a hash from
an arbitrary old journal does not prove that it is current. Export/copy a new journal
after objections or deletions before accepting that the recovery copy honors them.
Automatic continuous journal replication is not yet implemented.

## Restore to fresh storage

Create an empty dedicated database owned exclusively by the recovery administrator
on a separate instance. Set `BIZDAR_RESTORE_DATABASE_URL` privately to that target;
it is deliberately independent of the source connection. Do not put credentials
in shared commands or reports. The artifact destination and receipt path must be
new paths, with existing private parent directories.

```sh
uv run --extra recovery bizdar recovery restore \
  --key-file data/recovery/key --input data/recovery/generation-001.sealed \
  --artifacts data/restored-artifacts --receipt data/recovery/restore-001.json \
  --pg-bin /opt/homebrew/opt/libpq/bin
```

Before restoring, the command rejects populated/shared targets and revokes public
connection access. It authenticates the complete sealed stream before executing
SQL. Archive members must be regular, uniquely named files matching the bounded
manifest; traversal, links, missing members, size differences and hash differences
are rejected. Native restore runs in a single transaction without source owners or
ACLs. Public function execution is revoked.

Every restored application table must match the snapshot's row count and canonical
logical hash. Verified artifact files move into the fresh destination. Then old
running leases are expired/reaped, so a pre-backup token cannot publish into the
restored deployment. Pending work can be claimed with a new token. Unsettled budget
reservations stay reserved: a crashed worker may have spent its allowance. The
receipt discloses held reservations and the number of fenced jobs. Restore also
changes previously allowed sources to unknown, verified contact routes to
unresolved, and clears current campaign-policy heads. Denied sources and deleted
routes keep their stronger holds; immutable historical policies/reviews remain.
These planned recovery changes are recorded in append-only audit events after
snapshot verification. Copying a still-in-date approval does not establish that
it remains valid today.

A failed restore remains quarantined. Preserve the original backup and source.
For this initial command, an interruption after database restoration can require a
new empty target and new paths; in-place recovery of an interrupted receipt is not
yet implemented. Do not drop or overwrite a production database to retry.

## Replay the latest authoritative holds

Use the digest returned by the latest trusted journal export, not a digest supplied
by the old snapshot. The command checks source identity, verified target cluster/
database, artifact directory, current quarantine, journal age (at most 24 hours),
and that the journal is at least as new as the backup snapshot.

```sh
uv run --extra recovery bizdar recovery replay \
  --key-file data/recovery/key --input data/recovery/holds-001.sealed \
  --artifacts data/restored-artifacts --receipt data/recovery/restore-001.json \
  --expected-sha256 'REPLACE_WITH_LATEST_TRUSTED_JOURNAL_SHA256'
```

Replay uses deterministic suppression command IDs and existing audited database
operations. Repeating it does not duplicate suppression commands. Deleted route
status and expired capture metadata are reapplied; eligible expired raw files are
removed idempotently. A branch discovered after the backup retains its exclusion
when later reimported, even without its old parent link. Old saved exports fail
current checks after replay. Structured bytes shared with retained model/job
records are reported and kept; this is not a claim of complete personal-data erasure.

Replay keeps the database quarantined. Runtime role provisioning independently
checks the latest restore audit: it requires that restore's authenticated hold
replay with a journal capture no older than 24 hours. A replay for another restore,
a missing capture time or a stale capture cannot open runtime access. Legacy
quarantined receipts without action-approval invalidation require a fresh isolated
restore with the current command. After the first permitted role provisioning,
an immutable audit event records that transition; ordinary later role maintenance
does not demand that the live deployment be quarantined again. A subsequent restore
gets a new identity and must pass the gate again.

This access gate does not itself reapprove sources, contacts or policies. Before
any deployment switch, revalidate
current source/contact policies, identity/language/evidence state, deletion and
retention obligations, new restricted runtime roles, and any unknown budget usage
since the recovery point. Stop the old writers, retain the prior deployment for
rollback, and only then explicitly provision the replacement runtime and select
its configuration. No command here starts workers, grants runtime access, changes
the running workbench's database, or certifies first-release acceptance.

## Retention, orphan review and rollback

Keep multiple encrypted generations on the selected separate existing storage and
schedule a daily snapshot plus sufficiently frequent current hold-journal replication.
Exercise a monthly restore. Scheduling and a separate-storage destination remain
operator setup work; a local drill does not prove a 24-hour operational recovery point.
Apply the [retention controls](../governance.md) for each data
class; account for legal/accounting exceptions rather than deleting all history.

Artifact publication precedes database provenance, so a failed task can leave an
unreferenced file. Backup follows reachable references and does not indiscriminately
copy the whole store. For orphan cleanup, stop/drain writers and capture a fresh
verified generation first. Compare the full current database/job/feature/assessment
reference graph against content-addressed files, including queued and historical
records. Quarantine aged unreferenced candidates for review; retain their hashes,
sizes and original paths. Never delete from a stale backup's file list or while
writers can still commit a newly published artifact. Automatic orphan deletion is
not implemented. Temporary `.backup-stage-*`, `.restore-stage-*`, `.pg-client-*`
and `.sealing-*` directories/files may be removed only after confirming their
creating process has stopped and they are not the sole usable recovery copy.

If replacement verification fails, keep the current deployment selected. If a
problem appears after a planned switch, stop replacement writers and preserve its
new outcomes, suppressions and deletion holds before returning to the previous
runtime. Reconcile/replay that newer state first; rollback must not resurrect an
old export permission or erase newly recorded payments.

## Reproduce the independent-cluster drill

```sh
BIZDAR_PG_BIN=/opt/homebrew/opt/libpq/bin \
BIZDAR_TEST_RECOVERY_PEER=1 \
BIZDAR_RECOVERY_ACCEPTANCE_DIRECTORY=data/acceptance/recovery-drill \
PYTEST_ADDOPTS='-k recovery' make test-integration
```

The harness starts two independent loopback PostgreSQL 18.3 clusters on new
private directories and removes them after the test. Native-client absence is an
explicit skip, not a recovery pass. Tests cover snapshot isolation under a
concurrent commit, logical and artifact hashes, quarantine, archive attacks, old
lease rejection and resumed fenced publication, all suppression scopes, post-backup
branch reimport, expiration/deletion holds, journal freshness/binding, and the
actual CLI. Evidence contains only clearly synthetic data; its test key stays in
the private ignored directory. Separate-device loss, full personal-data erasure,
production-size RPO/RTO, continuous journal replication and operational activation
remain independent acceptance work.
