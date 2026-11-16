"""
Module: projects.py
Project: TeyvatCore
Description: Temporary compatibility layer for legacy project imports.
"""

# [START] PROJECTS-COMPAT-001: Re-export modular project handlers

from app.modules.projects.router import (
    router,
    get_my_projects,
    create_my_project,
    update_my_project,
    delete_my_project,
)

# [END] PROJECTS-COMPAT-001