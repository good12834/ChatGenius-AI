#!/usr/bin/env python
import os
os.chdir(r'C:\Users\goodp\ChatGenius-AI\backend')

from app import create_app

app = create_app()
lim_set = app.extensions['limiter']
print('Set:', lim_set)
lim = lim_set.pop()
print('Popped:', lim, type(lim))
print('has limit_manager:', hasattr(lim, 'limit_manager'))
if hasattr(lim, 'limit_manager'):
    lm = lim.limit_manager
    print('decorated_limits keys:', list(lm._decorated_limits.keys()))
    wk = 'app.routes.agent_routes.multi_agent_workflow.multi_agent_workflow'
    print('before clear:', lm._decorated_limits.get(wk))
    lm._decorated_limits[wk].clear()
    print('after clear:', lm._decorated_limits.get(wk))
lim_set.add(lim)
print('Done, set returned:', lim_set)
