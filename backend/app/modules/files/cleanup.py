
"""
TeyvatCore orphaned file maintenance utility.

Dry-run only in this initial implementation.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

import re

from app.shared.models import EmployeeFile

# [START] FILE-CLEANUP-003: Validate generated storage filenames
STORAGE_FILENAME_PATTERN = re.compile(
    r"^[0-9a-f]{32}\.(?:jpg|png|webp|pdf)$"
)


def is_valid_storage_filename(filename: str) -> bool:
    """Check whether a filename matches TeyvatCore's storage-key format."""
    return STORAGE_FILENAME_PATTERN.fullmatch(filename) is not None
# [END] FILE-CLEANUP-003

# [START] FILE-CLEANUP-002: Explicit dry-run configuration
def cleanup_orphaned_files(
    db: Session,
    upload_dir: Path,
    *,
    min_age_hours: int = 24,
    dry_run: bool = True,
) -> list[str]:
    """
    Identify old unreferenced files.

    Dry-run is the default. Physical deletion is not implemented yet.
    """
    if min_age_hours < 1:
        raise ValueError("min_age_hours must be at least 1")

    upload_dir = Path(upload_dir).resolve(strict=True)

    if not upload_dir.is_dir():
        raise ValueError("Upload path must be a directory")

    # If this query fails, cleanup stops without touching files.
    referenced = set(
        db.scalars(
            select(EmployeeFile.storage_key)
        ).all()
    )

    cutoff = (
        datetime.now(timezone.utc)
        - timedelta(hours=min_age_hours)
    ).timestamp()

    orphans = []

    # [START] FILE-CLEANUP-004: Filter cleanup candidates safely
    for path in upload_dir.iterdir():
        if path.is_symlink() or not path.is_file():
            continue

        if not is_valid_storage_filename(path.name):
            continue

        if path.name in referenced:
            continue

        if path.stat().st_mtime > cutoff:
            continue

        # [START] FILE-CLEANUP-005: Controlled orphan deletion
        if not dry_run:
            # Recheck the database immediately before deletion.
            still_referenced = db.scalars(
                select(EmployeeFile.storage_key).where(
                    EmployeeFile.storage_key == path.name
                )
            ).first()

            if still_referenced is not None:
                continue

            # Recheck filesystem conditions before unlinking.
            if path.is_symlink() or not path.is_file():
                continue

            if path.stat().st_mtime > cutoff:
                continue

            path.unlink()

        orphans.append(path.name)
        # [END] FILE-CLEANUP-005

    return sorted(orphans)
# [END] FILE-CLEANUP-001
