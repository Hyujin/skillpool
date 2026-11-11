"""
Module: main.py
Project: TeyvatCore
Description: Application entry point and API initialization.

Revision History:
    2026-11-10 | Initial creation | Set up FastAPI application | Eugene  Cortes
"""
# [START] APP-001: Initialize FastAPI application
from fastapi import FastAPI
from auth import router as auth_router
from fastapi.middleware.cors import CORSMiddleware
from skills import router as skills_router
from files import router as files_router
from certifications import router as certifications_router
from projects import router as projects_router

app = FastAPI(
    title="FastAPI Chatbot",
    version="0.1.0",
    description="Backend API for the chatbot platform."
)
# [END] APP-001


# [START] API-001: Health check endpoint
@app.get("/")
async def read_root():
    """Return a basic API status message."""
    return {"message": "Hello from FastAPI!"}
# [END] API-001

# [START] APP-002: Register authentication routes
app.include_router(auth_router)
# [END] APP-002

# [START] API-003: Register skills API
app.include_router(skills_router)
# [END] API-003

# [START] API-004: Register files API
app.include_router(files_router)
# [END] API-004

# [START] API-005: Register certifications API
app.include_router(certifications_router)
# [END] API-005

# [START] API-006: Register projects API
app.include_router(projects_router)
# [END] API-006

# [START] APP-003: Configure frontend CORS

from fastapi.middleware.cors import CORSMiddleware

# Add this middleware once, after app = FastAPI()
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