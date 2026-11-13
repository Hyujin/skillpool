"""
Module: security.py
Project: TeyvatCore
Description: Temporary compatibility layer for JWT utilities.
"""

# [START] SEC-COMPAT-001: Re-export JWT utilities

from app.core.security import (
    create_access_token,
    decode_access_token,
)

# [END] SEC-COMPAT-001