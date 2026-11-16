
"""
Module: skills.py
Project: TeyvatCore
Description: Temporary compatibility layer for legacy skills imports.
"""

# [START] SKILLS-COMPAT-001: Re-export modular skills router
from app.modules.skills.router import (
    router,
    get_skills,
    get_my_skills,
    add_my_skill,
    update_my_skill,
    delete_my_skill,
)
# [END] SKILLS-COMPAT-001