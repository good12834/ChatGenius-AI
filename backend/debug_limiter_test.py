#!/usr/bin/env python
import os
os.chdir(r'C:\Users\goodp\ChatGenius-AI\backend')

from app import create_app

app = create_app()
# Check limiter state before test
limiter = app.extensions.get("limiter")
if limiter is not None and hasattr(limiter, "limit_manager"):
    lm = limiter.limit_manager
    workflow_key = "app.routes.agent_routes.multi_agent_workflow.multi_agent_workflow"
    limits_before = lm._decorated_limits.get(workflow_key)
    print("Limits BEFORE test:", limits_before)
    # Now clear
    for key in list(lm._decorated_limits.keys()):
        lm._decorated_limits[key].clear()
    limits_after = lm._decorated_limits.get(workflow_key)
    print("Limits AFTER clear:", limits_after)
else:
    print("No limiter found")

# Now try making a test client request
with app.test_client() as client:
    # Create JWT token
    from flask_jwt_extended import create_access_token
    # We need a user - let's just check the limit state
    print("\nClient test completed")
    # Check limits after client usage
    limits_after_client = lm._decorated_limits.get(workflow_key)
    print("Limits AFTER client:", limits_after_client)
