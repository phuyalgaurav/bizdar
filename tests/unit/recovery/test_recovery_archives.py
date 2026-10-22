import hashlib
import io
import json
import os
import tarfile

import pytest

from bizdar.recovery.sealed import publish_sealed
from bizdar.recovery.snapshots import Limits, unpack_backup


def archive(tmp_path, members, *, manifest=None):
    body = b"synthetic dump"
    if manifest is None:
        manifest = {
            "format": "bizdar-backup-v1",
            "files": {
                "database.dump": {"bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}
            },
        }
    source = io.BytesIO()
    with tarfile.open(fileobj=source, mode="w") as tar:
        contents = [("manifest.json", json.dumps(manifest).encode(), tarfile.REGTYPE), *members]
        for name, value, kind in contents:
            info = tarfile.TarInfo(name)
            info.type = kind
            info.size = len(value) if kind == tarfile.REGTYPE else 0
            tar.addfile(info, io.BytesIO(value) if info.size else None)
    source.seek(0)
    tmp_path.chmod(0o700)
    target, key = tmp_path / "input.sealed", os.urandom(32)
    publish_sealed(source, target, key)
    staging = tmp_path / "stage"
    staging.mkdir(mode=0o700)
    return target, staging, key


@pytest.mark.parametrize(
    "members,match",
    [
        ([("../outside", b"bad", tarfile.REGTYPE)], "differs"),
        ([("database.dump", b"", tarfile.SYMTYPE)], "non-regular"),
        ([("database.dump", b"synthetic dump", tarfile.REGTYPE)] * 2, "duplicate"),
        ([], "incomplete"),
        ([("database.dump", b"short", tarfile.REGTYPE)], "differs"),
        ([("database.dump", b"Xynthetic dump", tarfile.REGTYPE)], "checksum"),
    ],
    ids=["traversal", "symlink", "duplicate", "missing", "size", "checksum"],
)
def test_archive_boundary_rejects_invalid_members_before_restore(tmp_path, members, match):
    target, staging, key = archive(tmp_path, members)
    with pytest.raises(ValueError, match=match):
        unpack_backup(target, staging, key, Limits())
    assert not (tmp_path / "outside").exists()


def test_manifest_cannot_declare_paths_outside_staging(tmp_path):
    manifest = {
        "format": "bizdar-backup-v1",
        "files": {
            "database.dump": {"bytes": 0, "sha256": "a" * 64},
            "../../outside": {"bytes": 1, "sha256": "b" * 64},
        },
    }
    target, staging, key = archive(tmp_path, [], manifest=manifest)
    with pytest.raises(ValueError, match="file entry"):
        unpack_backup(target, staging, key, Limits())
    assert not (tmp_path / "outside").exists()
