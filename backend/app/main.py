"""
Module: app/main.py
Project: TeyvatCore
Description: FastAPI application entry point and router registration.
"""

# [START] APP-001: Initialize FastAPI application

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

# Existing routers remain in backend/ during migration.
# [START] APP-004: Modular authentication router
from app.modules.auth.router import router as auth_router
# [END] APP-004from auth import router as auth_router
from skills import router as skills_router
from files import router as files_router
from certifications import router as certifications_router
from projects import router as projects_router

app = FastAPI(
    title="TeyvatCore API",
    version="0.1.0",
    description="Employee skills, project staffing, and HR management API.",
)

# [END] APP-001


# [START] APP-002: Register existing API routes

app.include_router(auth_router)
app.include_router(skills_router)
app.include_router(files_router)
app.include_router(certifications_router)
app.include_router(projects_router)

# [END] APP-002


# [START] APP-003: Configure frontend CORS

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

# [END] APP-003


# [START] API-001: Health check endpoint

@app.get("/")
async def read_root():
    """Return a basic API status message."""
    return {"message": "Hello from FastAPI!"}

# [END] API-001