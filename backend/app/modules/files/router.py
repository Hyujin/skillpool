"""
Module: files.py
Project: SkillPool
Description: Upload, list, download, and delete employee profile files.
Revision History:
    2026-11-10 | Initial creation | Configure SQLAlchemy connection | Eugene  Cortes
"""

import uuid
from pathlib import Path

# [START] FILES-PATH-IMPORTS

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Path as PathParam,
    UploadFile,
    status,
)
# [END] FILES-PATH-IMPORTS

import logging

from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session
from pathlib import Path

from app.core.authorization import Permission
from app.modules.auth.router import get_db, require_permission
from app.shared.models import Employee, EmployeeFile

router = APIRouter(prefix="/employees/me/files", tags=["Files"])

logger = logging.getLogger(__name__)

UPLOAD_DIR = Path(__file__).resolve().parent / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

MAX_BYTES = 5 * 1024 * 1024  # 5 MB

ALLOWED = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "application/pdf": ".pdf",
}

SIGNATURES = {
    "image/jpeg": b"\xff\xd8\xff",
    "image/png": b"\x89PNG\r\n\x1a\n",
    "application/pdf": b"%PDF-",
}
KINDS = {"avatar", "resume", "certificate", "other"}

# [START] FILES-CONTENT-TYPE-DETECTION

def detect_content_type(data: bytes) -> str | None:
    """Identify the file type from its first bytes, not its name."""

    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"

    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"

    if data.startswith(b"%PDF-"):
        return "application/pdf"

    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"

    return None

# [END] FILES-CONTENT-TYPE-DETECTION

class EmployeeFileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    original_filename: str
    content_type: str
    size_bytes: int


@router.post("", response_model=EmployeeFileOut, status_code=status.HTTP_201_CREATED)
def upload_file(
    kind: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    employee: Employee = Depends(require_permission(Permission.FILES_MANAGE)),
):
    if kind not in KINDS:
        raise HTTPException(400, "Invalid file kind.")

    # Read in chunks and stop early if the file is too large
    data = bytearray()
    while chunk := file.file.read(1024 * 1024):
        data.extend(chunk)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "File exceeds the 5 MB limit.")

    if not data:
        raise HTTPException(400, "File is empty.")

    content_type = detect_content_type(data)

    if content_type not in ALLOWED:
        raise HTTPException(
            status_code=415,
            detail="Unsupported file type.",
        )

    if kind == "avatar" and not content_type.startswith("image/"):
        raise HTTPException(
            status_code=400,
            detail="A profile picture must be an image.",
        )

    storage_key = f"{uuid.uuid4().hex}{ALLOWED[content_type]}"
    path = UPLOAD_DIR / storage_key
    path.write_bytes(data)

    old_path = None
    try:
        if kind == "avatar":  # replace the existing avatar
            old = db.scalar(
                select(EmployeeFile).where(
                    EmployeeFile.employee_id == employee.id,
                    EmployeeFile.kind == "avatar",
                )
            )
            if old:
                old_path = UPLOAD_DIR / old.storage_key
                db.delete(old)
                db.flush()

        record = EmployeeFile(
            employee_id=employee.id,
            kind=kind,
            original_filename=(
                (file.filename or "upload")
                .replace("\\", "/")
                .rsplit("/", 1)[-1][:255]
            ),
            storage_key=storage_key,
            content_type=content_type,
            size_bytes=len(data),
        )
        db.add(record)
        db.commit()
    except Exception:
        db.rollback()
        path.unlink(missing_ok=True)
        raise

    if old_path:
        try:
            old_path.unlink(missing_ok=True)
        except OSError:
            logger.exception(
                "Failed to remove previous avatar file: %s",
                old_path.name,
            )

    return record


@router.get("", response_model=list[EmployeeFileOut])
def list_files(
    db: Session = Depends(get_db),
    employee: Employee = Depends(require_permission(Permission.FILES_MANAGE)),
):
    return db.scalars(
        select(EmployeeFile)
        .where(EmployeeFile.employee_id == employee.id)
        .order_by(EmployeeFile.uploaded_at.desc())
    ).all()


def _get_owned_file(db: Session, file_id: int, employee: Employee) -> EmployeeFile:
    record = db.scalar(
        select(EmployeeFile).where(
            EmployeeFile.id == file_id,
            EmployeeFile.employee_id == employee.id,  # ownership check
        )
    )
    if record is None:
        raise HTTPException(404, "File not found.")
    return record


@router.get("/{file_id}")
def download_file(
    file_id: int = PathParam(ge=1, le=2147483647),
    db: Session = Depends(get_db),
    employee: Employee = Depends(require_permission(Permission.FILES_MANAGE)),
):
    record = _get_owned_file(db, file_id, employee)
    path = UPLOAD_DIR / record.storage_key
    if not path.exists():
        raise HTTPException(404, "File is missing from storage.")
    return FileResponse(
        path, media_type=record.content_type, filename=record.original_filename
    )


@router.delete("/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_file(
    file_id: int = PathParam(ge=1, le=2147483647),
    db: Session = Depends(get_db),
    employee: Employee = Depends(require_permission(Permission.FILES_MANAGE)),
):
    record = _get_owned_file(db, file_id, employee)
    path = UPLOAD_DIR / record.storage_key
    db.delete(record)
    db.commit()
    path.unlink(missing_ok=True)
