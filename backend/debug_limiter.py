#!/usr/bin/env python
import os
os.chdir(r'C:\Users\goodp\ChatGenius-AI\backend')
from app import create_app
app = create_app()
with app.app_context():
    from app.extensions import limiter
    print("Has limit_manager:", hasattr(limiter, "limit_manager"))
    if hasattr(limiter, "limit_manager"):
        lm = limiter.limit_manager
        print("Type:", type(lm))
        print("Has _limits:", hasattr(lm, "_limits"))
        if hasattr(lm, "_limits"):
            print("_limits value:", lm._limits)
        # Try to see what keys exist
        print("Keys:", list(lm._limits.keys()) if hasattr(lm, "_limits") and lm._limits else "N/A")
