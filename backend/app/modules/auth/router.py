
"""
Module: auth.py
Project: TeyvatCore
Description: Employee registration and password hashing.
Revision History:
    2026-11-10 | Initial creation | Add development registration API | Eugene  Cortes
"""

# [START] AUTH-IMPORTS-002: HTTP bearer authentication
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
# [END] AUTH-IMPORTS-002
from fastapi import APIRouter, Depends, HTTPException, status
from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.orm import Session

# [START] AUTH-IMPORTS-001: Modular authentication dependencies

from app.core.database import SessionLocal
from app.core.security import create_access_token, decode_access_token

# Existing models and schemas remain in backend/ for now.
from app.shared.models import Employee
from app.shared.schemas import EmployeeCreate, EmployeeResponse, EmployeeLogin, LoginResponse

# [END] AUTH-IMPORTS-001


# [START] AUTH-001: Configure authentication utilities
router = APIRouter(prefix="/auth", tags=["Authentication"])
password_hash = PasswordHash.recommended()


def get_db():
    """Provide a database session for each request."""
    with SessionLocal() as session:
        yield session
# [END] AUTH-001


# [START] AUTH-002: Register employee (development only)
@router.post(
    "/register",
    response_model=EmployeeResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_employee(
    data: EmployeeCreate,
    db: Session = Depends(get_db),
):
    """Create a development employee account."""

    email = str(data.email).lower()

    existing = db.scalar(
        select(Employee).where(Employee.email == email)
    )

    if existing:
        raise HTTPException(
            status_code=409,
            detail="Employee email already exists",
        )

    employee = Employee(
        email=email,
        full_name=data.full_name.strip(),
        hashed_password=password_hash.hash(data.password),
        role="employee",
        is_active=True,
    )

    db.add(employee)
    db.commit()
    db.refresh(employee)

    return employee
# [END] AUTH-002


# [START] AUTH-003: Authenticate employee credentials
@router.post("/login", response_model=LoginResponse)
def login_employee(
    data: EmployeeLogin,
    db: Session = Depends(get_db),
):
    """Verify employee credentials against PostgreSQL."""

    email = str(data.email).lower()

    employee = db.scalar(
        select(Employee).where(Employee.email == email)
    )

    invalid_credentials = HTTPException(
        status_code=401,
        detail="Invalid email or password",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if employee is None:
        raise invalid_credentials

    if not password_hash.verify(
        data.password,
        employee.hashed_password,
    ):
        raise invalid_credentials

    if not employee.is_active:
        raise HTTPException(
            status_code=403,
            detail="Employee account is inactive",
        )

    access_token = create_access_token(employee.id)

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
            detail="Employee account is inactive",
        )

    return employee
# [END] AUTH-005


# [START] AUTH-006: Protected employee profile endpoint
@router.get("/me", response_model=EmployeeResponse)
def get_my_profile(
    current_employee: Employee = Depends(get_current_employee),
):
    """Return the currently authenticated employee's profile."""
    return current_employee
# [END] AUTH-006

