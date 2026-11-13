"""
Module: auth.py
Project: TeyvatCore
Description: Compatibility layer for legacy authentication imports.
"""

# [START] AUTH-COMPAT-001: Re-export modular authentication

from app.modules.auth.router import (
    router,
    password_hash,
    get_db,
    register_employee,
    login_employee,
    bearer_scheme,
    get_current_employee,
    get_my_profile,
)

# [END] AUTH-COMPAT-001