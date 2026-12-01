
"""
Module: auth.py
Project: SkillPool
Description: Employee registration and password hashing.
Revision History:
    2026-11-10 | Initial creation | Add development registration API | Eugene  Cortes
"""

# [START] AUTH-IMPORTS-002: HTTP bearer authentication
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
# [END] AUTH-IMPORTS-002
from fastapi import APIRouter, Depends, HTTPException, Response, status
from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.orm import Session

# [START] AUTH-IMPORTS-001: Modular authentication dependencies

from app.core.database import SessionLocal
from app.core.authorization import Permission, enforce_permission
from app.core.security import create_access_token, decode_access_token

# Existing models and schemas remain in backend/ for now.
from app.shared.models import Employee
from app.shared.schemas import EmployeeResponse, EmployeeLogin, LoginResponse
from app.modules.auth.accounts import ActivateAccount, PENDING_PASSWORD, activate, email_key

# [END] AUTH-IMPORTS-001


# [START] AUTH-001: Configure authentication utilities
router = APIRouter(prefix="/auth", tags=["Authentication"])
password_hash = PasswordHash.recommended()


def get_db():
    """Provide a database session for each request."""
    with SessionLocal() as session:
        yield session
# [END] AUTH-001


INACTIVE_ACCOUNT = {"code": "ACCOUNT_INACTIVE", "message": "Employee account is inactive"}


# [START] AUTH-003: Authenticate employee credentials
@router.post("/login", response_model=LoginResponse)
def login_employee(
    data: EmployeeLogin,
    response: Response,
    db: Session = Depends(get_db),
):
    """Verify employee credentials against PostgreSQL."""

    email = email_key(data.email)

    employee = db.scalar(
        select(Employee).where(Employee.email == email)
    )

    invalid_credentials = HTTPException(
        status_code=401,
        detail="Invalid email or password",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if employee is None or employee.hashed_password == PENDING_PASSWORD:
        raise invalid_credentials

    if not password_hash.verify(
        data.password,
        employee.hashed_password,
    ):
        raise invalid_credentials

    if not employee.is_active:
        raise HTTPException(
            status_code=403,
            detail=INACTIVE_ACCOUNT,
        )

    access_token = create_access_token(employee.id)
    response.headers["Cache-Control"] = "no-store"

    return {
        "message": "Login successful",
        "employee": employee,
        "access_token": access_token,
        "token_type": "bearer",
    }
# [END] AUTH-003


# [START] AUTH-005: Validate authenticated employee
bearer_scheme = HTTPBearer(auto_error=False)

def get_current_employee(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> Employee:
    """Validate the JWT and retrieve the active employee."""

    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired authentication token",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if credentials is None:
        raise unauthorized

    try:
        employee_id = decode_access_token(credentials.credentials)
    except ValueError:
        raise unauthorized

    employee = db.get(Employee, employee_id)

    if employee is None:
        raise unauthorized

    if not employee.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=INACTIVE_ACCOUNT,
        )

    return employee
# [END] AUTH-005


def require_permission(permission: Permission, *, detail: str = "Permission denied"):
    def dependency(employee: Employee = Depends(get_current_employee)) -> Employee:
        enforce_permission(employee, permission, detail=detail)
        return employee

    return dependency


# [START] AUTH-006: Protected employee profile endpoint
@router.get("/me", response_model=EmployeeResponse)
def get_my_profile(
    current_employee: Employee = Depends(require_permission(Permission.IDENTITY_READ)),
):
    """Return the currently authenticated employee's profile."""
    return current_employee


@router.post("/activate", status_code=204)
def activate_account(payload: ActivateAccount, db: Session = Depends(get_db)):
    activate(db, payload, password_hash.hash)
# [END] AUTH-006

