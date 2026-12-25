"""
Module: app/main.py
Project: SkillPool
Description: FastAPI application entry point and router registration.
"""

# [START] APP-001: Initialize FastAPI application

from os import getenv
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse


# [START] APP-004: Modular authentication router
from app.modules.auth.router import router as auth_router
from app.modules.auth.administration import router as account_administration_router
# [END] APP-004

# [START] APP-005: Modular skills router
from app.modules.skills.router import router as skills_router
# [END] APP-005

# [START] APP-006: Modular projects router
from app.modules.projects.router import router as projects_router
# [END] APP-006

# [START] APP-007: Modular certifications router
from app.modules.certifications.router import router as certifications_router
# [END] APP-007

# [START] APP-008: Modular files router
from app.modules.files.router import router as files_router
from app.modules.manager.router import router as manager_router
from app.modules.performance import router as performance_router
from app.modules.profile import router as profile_router
from app.modules.hr.personnel import router as hr_router
from app.modules.hr.onboarding import router as hr_onboarding_router
from app.modules.hr.employment import router as hr_employment_router
from app.modules.hr.reporting import router as hr_reporting_router
from app.modules.hr.reporting_corrections import router as hr_reporting_correction_router
from app.modules.hr.reconciliation_exceptions import router as hr_reconciliation_exceptions_router
from app.modules.hr.correction_requests import router as hr_correction_requests_router
# [END] APP-008


app = FastAPI(
    title="SkillPool API",
    version="0.1.0",
    description="Workforce skills management and AI-assisted project staffing platform",
)

# [END] APP-001


# [START] APP-002: Register existing API routes

app.include_router(auth_router)
app.include_router(account_administration_router)
app.include_router(skills_router)
app.include_router(files_router)
app.include_router(certifications_router)
app.include_router(projects_router)
app.include_router(manager_router)
app.include_router(performance_router)
app.include_router(profile_router)
app.include_router(hr_router)
app.include_router(hr_onboarding_router)
app.include_router(hr_employment_router)
app.include_router(hr_reporting_router)
app.include_router(hr_reporting_correction_router)
app.include_router(hr_reconciliation_exceptions_router)
app.include_router(hr_correction_requests_router)

# [END] APP-002


# [START] APP-003: Configure frontend CORS

def trusted_frontend_origins():
    origins = ["http://localhost:5173", "http://127.0.0.1:5173"]
    for value in getenv("SKILLPOOL_CORS_TRUSTED_ORIGINS", "").split(","):
        origin = value.strip()
        if not origin:
            continue
        try:
            url = urlsplit(origin)
            port = url.port
            valid = (url.scheme in {"http", "https"} and url.hostname and url.username is None
                     and (port is None or port > 0)
                     and origin == f"{url.scheme}://{url.netloc}" and "*" not in origin
                     and not any(character.isspace() for character in origin))
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("SKILLPOOL_CORS_TRUSTED_ORIGINS must contain exact HTTP(S) origins.")
        if origin not in origins:
            origins.append(origin)
    return origins


app.add_middleware(
    CORSMiddleware,
    allow_origins=trusted_frontend_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, error: RequestValidationError):
    if (request.url.path.rstrip("/") in {"/auth/login", "/auth/activate", "/employees/me/profile"}
            or request.url.path.startswith(("/administration/accounts", "/administration/account-handoffs", "/hr/",
                                           "/employees/me/official-record"))):
        return JSONResponse(status_code=422, content={"detail": [
            {key: issue[key] for key in ("type", "loc", "msg")} for issue in error.errors()
        ]}, headers={"Cache-Control": "no-store"})
    return await request_validation_exception_handler(request, error)

# [END] APP-003


# [START] API-001: Health check endpoint

@app.get("/")
async def read_root():
    """Return a basic API status message."""
    return {"message": "SkillPool API is running"}

# [END] API-001
