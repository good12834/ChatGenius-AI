#!/usr/bin/env python
import os

path = r'C:\Users\goodp\ChatGenius-AI\backend'

for root, dirs, files in os.walk(path):
    for f in files:
        if f.endswith('.py') and 'venv' not in root:
            fullpath = os.path.join(root, f)
            try:
                with open(fullpath, 'r') as fh:
                    content = fh.read()
                    if 'limiter' in content.lower():
                        print(f'=== {fullpath} ===')
                        for i, line in enumerate(content.split('\n'), 1):
                            if 'limit' in line.lower() or 'default' in line.lower() or 'rate' in line.lower() or '429' in line.lower():
                                print(f'  Line {i}: {line}')
            except:
                pass