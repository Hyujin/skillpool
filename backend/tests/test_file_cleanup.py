
import os
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock
import pytest
from unittest.mock import patch

from app.modules.files.cleanup import cleanup_orphaned_files


# [START] TEST-FILE-CLEANUP-001: Detect orphaned file
def test_detect_orphaned_file(tmp_path):
    orphan = tmp_path / "a3f7c8d91e204b6a9c5d123456789abc.png"
    orphan.write_bytes(b"orphan test content")

    old_timestamp = (
        datetime.now(timezone.utc)
        - timedelta(hours=48)
    ).timestamp()

    os.utime(
        orphan,
        (old_timestamp, old_timestamp),
    )

    db = Mock()
    db.scalars.return_value.all.return_value = []

    result = cleanup_orphaned_files(
        db,
        tmp_path,
    )

    assert result == ["a3f7c8d91e204b6a9c5d123456789abc.png"]
    assert orphan.exists()
# [END] TEST-FILE-CLEANUP-001


# [START] TEST-FILE-CLEANUP-002: Protect database-referenced file
def test_protect_referenced_file(tmp_path):
    filename = "b4e8d9c02f314a7b8d6e123456789ab.png"    
    referenced_file = tmp_path / "active.png"
    referenced_file.write_bytes(b"active file content")

    old_timestamp = (
        datetime.now(timezone.utc)
        - timedelta(hours=48)
    ).timestamp()

    os.utime(
        referenced_file,
        (old_timestamp, old_timestamp),
    )

    db = Mock()
    db.scalars.return_value.all.return_value = [
        "active.png"
    ]

    result = cleanup_orphaned_files(
        db,
        tmp_path,
    )

    assert result == []
    assert referenced_file.exists()
# [END] TEST-FILE-CLEANUP-002

# [START] TEST-FILE-CLEANUP-003: Protect recent uploads
# [START] TEST-FILE-CLEANUP-003: Protect recent uploads
def test_recent_unreferenced_file_is_not_orphaned(tmp_path):
    filename = "a" * 32 + ".png"

    recent_file = tmp_path / filename
    recent_file.write_bytes(b"upload in progress")

    db = Mock()
    db.scalars.return_value.all.return_value = []

    result = cleanup_orphaned_files(
        db,
        tmp_path,
        min_age_hours=24,
    )

    assert result == []
    assert recent_file.exists()
# [END] TEST-FILE-CLEANUP-003

# [START] TEST-FILE-CLEANUP-004: Stop cleanup when database query fails
def test_cleanup_stops_when_database_query_fails(tmp_path):
    orphan = tmp_path / "orphan.png"
    orphan.write_bytes(b"important file content")

    old_timestamp = (
        datetime.now(timezone.utc) - timedelta(hours=48)
    ).timestamp()

    os.utime(orphan, (old_timestamp, old_timestamp))

    db = Mock()
    db.scalars.side_effect = RuntimeError("Database unavailable")

    with pytest.raises(RuntimeError, match="Database unavailable"):
        cleanup_orphaned_files(db, tmp_path)

    assert orphan.exists()
    assert orphan.read_bytes() == b"important file content"
# [END] TEST-FILE-CLEANUP-004

# [START] TEST-FILE-CLEANUP-005: Reject invalid minimum file age
@pytest.mark.parametrize("min_age_hours", [0, -1, -24])
def test_cleanup_rejects_invalid_min_age(tmp_path, min_age_hours):
    db = Mock()

    with pytest.raises(ValueError, match="min_age_hours must be at least 1"):
        cleanup_orphaned_files(
            db,
            tmp_path,
            min_age_hours=min_age_hours,
        )

    db.scalars.assert_not_called()
# [END] TEST-FILE-CLEANUP-005

# [START] TEST-FILE-CLEANUP-006: Ignore symbolic links
def test_cleanup_ignores_symbolic_links(tmp_path):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()

    external_file = tmp_path / "important.txt"
    external_file.write_bytes(b"do not touch")

    old_timestamp = (
        datetime.now(timezone.utc) - timedelta(hours=48)
    ).timestamp()

    os.utime(external_file, (old_timestamp, old_timestamp))

    symlink = upload_dir / "linked-file.png"

    try:
        symlink.symlink_to(external_file)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"Symlinks unavailable: {exc}")

    db = Mock()
    db.scalars.return_value.all.return_value = []

    result = cleanup_orphaned_files(db, upload_dir)

    assert result == []
    assert symlink.is_symlink()
    assert external_file.exists()
    assert external_file.read_bytes() == b"do not touch"
# [END] TEST-FILE-CLEANUP-006
# [START] TEST-FILE-CLEANUP-007: Reject invalid upload directories
@pytest.mark.parametrize("invalid_path_type", ["missing", "file"])
def test_cleanup_rejects_invalid_upload_directory(
    tmp_path,
    invalid_path_type,
):
    db = Mock()

    if invalid_path_type == "missing":
        upload_dir = tmp_path / "nonexistent"
    else:
        upload_dir = tmp_path / "not-a-directory.txt"
        upload_dir.write_text("important content")

    with pytest.raises((ValueError, FileNotFoundError)):
        cleanup_orphaned_files(db, upload_dir)

    db.scalars.assert_not_called()

    if invalid_path_type == "file":
        assert upload_dir.read_text() == "important content"
# [END] TEST-FILE-CLEANUP-007
# [START] TEST-FILE-CLEANUP-008: Ignore nested directories
def test_cleanup_ignores_nested_directories(tmp_path):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()

    nested_dir = upload_dir / "important"
    nested_dir.mkdir()

    nested_file = nested_dir / "document.pdf"
    nested_file.write_bytes(b"important nested content")

    old_timestamp = (
        datetime.now(timezone.utc) - timedelta(hours=48)
    ).timestamp()

    os.utime(nested_file, (old_timestamp, old_timestamp))

    db = Mock()
    db.scalars.return_value.all.return_value = []

    result = cleanup_orphaned_files(db, upload_dir)

    assert result == []
    assert nested_dir.exists()
    assert nested_file.exists()
    assert nested_file.read_bytes() == b"important nested content"
# [END] TEST-FILE-CLEANUP-008

# [START] TEST-FILE-CLEANUP-009: Dry-run must preserve orphaned files
def test_cleanup_dry_run_preserves_orphaned_file(tmp_path):
    filename = "c5f9e0d13a424b8c9e7f123456789abc.png"
    orphan = tmp_path / filename
    orphan.write_bytes(b"important orphan content")

    old_timestamp = (
        datetime.now(timezone.utc) - timedelta(hours=48)
    ).timestamp()

    os.utime(orphan, (old_timestamp, old_timestamp))

    db = Mock()
    db.scalars.return_value.all.return_value = []

    result = cleanup_orphaned_files(
        db,
        tmp_path,
        min_age_hours=24,
        dry_run=True,
    )

    assert result == [filename]
    assert orphan.exists()
    assert orphan.read_bytes() == b"important orphan content"
# [END] TEST-FILE-CLEANUP-009

# [START] TEST-FILE-CLEANUP-010: Ignore unexpected storage filenames
def test_cleanup_ignores_unexpected_filenames(tmp_path):
    filenames = [
        "important-backup.pdf",
        "notes.txt",
        "orphan.png",
        "1234567890abcdef1234567890abcdef.exe",
    ]

    old_timestamp = (
        datetime.now(timezone.utc) - timedelta(hours=48)
    ).timestamp()

    for filename in filenames:
        path = tmp_path / filename
        path.write_bytes(b"important content")
        os.utime(path, (old_timestamp, old_timestamp))

    db = Mock()
    db.scalars.return_value.all.return_value = []

    result = cleanup_orphaned_files(db, tmp_path)

    assert result == []

    for filename in filenames:
        assert (tmp_path / filename).exists()
# [END] TEST-FILE-CLEANUP-010

# [START] TEST-FILE-CLEANUP-002: Protect database-referenced files
def test_referenced_file_is_not_orphaned(tmp_path):
    filename = "b4e8d9c02f314a7b8d6e123456789abc.png"

    referenced_file = tmp_path / filename
    referenced_file.write_bytes(b"important referenced content")

    old_timestamp = (
        datetime.now(timezone.utc) - timedelta(hours=48)
    ).timestamp()

    os.utime(referenced_file, (old_timestamp, old_timestamp))

    db = Mock()
    db.scalars.return_value.all.return_value = [filename]

    result = cleanup_orphaned_files(db, tmp_path)

    assert result == []
    assert referenced_file.exists()
    assert referenced_file.read_bytes() == b"important referenced content"
# [END] TEST-FILE-CLEANUP-002

# [START] TEST-FILE-CLEANUP-012: Delete orphan only when explicitly authorized
def test_cleanup_deletes_orphan_when_dry_run_disabled(tmp_path):
    filename = "a" * 32 + ".png"
    orphan = tmp_path / filename
    orphan.write_bytes(b"orphan content")

    old_timestamp = (
        datetime.now(timezone.utc) - timedelta(hours=48)
    ).timestamp()

    os.utime(orphan, (old_timestamp, old_timestamp))

    # [START] TEST-FILE-CLEANUP-012: Mock both database reference checks
    db = Mock()

    # Initial scan: no referenced files.
    db.scalars.return_value.all.return_value = []

    # Pre-deletion check: file is still unreferenced.
    db.scalars.return_value.first.return_value = None
    # [END] TEST-FILE-CLEANUP-012

    result = cleanup_orphaned_files(
        db,
        tmp_path,
        min_age_hours=24,
        dry_run=False,
    )

    assert result == [filename]
    assert not orphan.exists()
# [END] TEST-FILE-CLEANUP-012
# [START] TEST-FILE-CLEANUP-013: Protect newly referenced files
def test_cleanup_preserves_file_referenced_before_deletion(tmp_path):
    filename = "b" * 32 + ".pdf"
    file_path = tmp_path / filename
    file_path.write_bytes(b"important document")

    old_timestamp = (
        datetime.now(timezone.utc) - timedelta(hours=48)
    ).timestamp()

    os.utime(file_path, (old_timestamp, old_timestamp))

    db = Mock()

    # Initial scan: file is not referenced.
    db.scalars.return_value.all.return_value = []

    # Before deletion: another operation has referenced the file.
    db.scalars.return_value.first.return_value = filename

    result = cleanup_orphaned_files(
        db,
        tmp_path,
        min_age_hours=24,
        dry_run=False,
    )

    assert result == []
    assert file_path.exists()
    assert file_path.read_bytes() == b"important document"

    # Confirm both database checks occurred.
    assert db.scalars.call_count == 2
# [END] TEST-FILE-CLEANUP-013

# [START] TEST-FILE-CLEANUP-014: Stop deletion when database recheck fails
def test_cleanup_stops_when_database_recheck_fails(tmp_path):
    filename = "d" * 32 + ".pdf"
    file_path = tmp_path / filename
    file_path.write_bytes(b"important document")

    old_timestamp = (
        datetime.now(timezone.utc) - timedelta(hours=48)
    ).timestamp()

    os.utime(file_path, (old_timestamp, old_timestamp))

    db = Mock()

    initial_result = Mock()
    initial_result.all.return_value = []

    recheck_result = Mock()
    recheck_result.first.side_effect = RuntimeError(
        "Database connection lost"
    )

    db.scalars.side_effect = [
        initial_result,
        recheck_result,
    ]

    with pytest.raises(RuntimeError, match="Database connection lost"):
        cleanup_orphaned_files(
            db,
            tmp_path,
            min_age_hours=24,
            dry_run=False,
        )

    assert file_path.exists()
    assert file_path.read_bytes() == b"important document"
    assert db.scalars.call_count == 2
# [END] TEST-FILE-CLEANUP-014

# [START] TEST-FILE-CLEANUP-015: Handle filesystem deletion failure
def test_cleanup_handles_file_deletion_failure(tmp_path):
    filename = "e" * 32 + ".png"
    file_path = tmp_path / filename
    file_path.write_bytes(b"important file")

    old_timestamp = (
        datetime.now(timezone.utc) - timedelta(hours=48)
    ).timestamp()

    os.utime(file_path, (old_timestamp, old_timestamp))

    db = Mock()
    db.scalars.return_value.all.return_value = []
    db.scalars.return_value.first.return_value = None

    with patch(
        "app.modules.files.cleanup.Path.unlink",
        side_effect=PermissionError("Permission denied"),
    ):
        with pytest.raises(PermissionError, match="Permission denied"):
            cleanup_orphaned_files(
                db,
                tmp_path,
                min_age_hours=24,
                dry_run=False,
            )

    assert file_path.exists()
    assert file_path.read_bytes() == b"important file"
# [END] TEST-FILE-CLEANUP-015

# [START] TEST-FILE-CLEANUP-016: Clean only eligible files
def test_cleanup_handles_mixed_files_correctly(tmp_path):
    orphan_name = "a" * 32 + ".png"
    referenced_name = "b" * 32 + ".pdf"
    recent_name = "c" * 32 + ".webp"

    orphan = tmp_path / orphan_name
    referenced = tmp_path / referenced_name
    recent = tmp_path / recent_name

    orphan.write_bytes(b"old orphan")
    referenced.write_bytes(b"referenced document")
    recent.write_bytes(b"recent upload")

    old_timestamp = (
        datetime.now(timezone.utc) - timedelta(hours=48)
    ).timestamp()

    os.utime(orphan, (old_timestamp, old_timestamp))
    os.utime(referenced, (old_timestamp, old_timestamp))

    db = Mock()

    # Initial database scan
    db.scalars.return_value.all.return_value = [
        referenced_name
    ]

    # Pre-deletion check for the orphan
    db.scalars.return_value.first.return_value = None

    result = cleanup_orphaned_files(
        db,
        tmp_path,
        min_age_hours=24,
        dry_run=False,
    )

    assert result == [orphan_name]

    assert not orphan.exists()

    assert referenced.exists()
    assert referenced.read_bytes() == b"referenced document"

    assert recent.exists()
    assert recent.read_bytes() == b"recent upload"

    assert db.scalars.call_count == 2
# [END] TEST-FILE-CLEANUP-016