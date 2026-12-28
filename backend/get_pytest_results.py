#!/usr/bin/env python
import subprocess
import sys

result = subprocess.run(
    [sys.executable, '-m', 'pytest', 'tests/test_data_research_document.py', '-v'],
    capture_output=True, text=True, cwd=r'C:\Users\goodp\ChatGenius-AI\backend'
)

output = result.stdout + result.stderr

# Write to file
with open('pytest_results.txt', 'w', encoding='utf-8') as f:
    f.write(output)

print('Done - results written to pytest_results.txt')
print('STDOUT lines:', len(output.split('\n')))
print('STDERR lines:', len(result.stderr.split('\n')) if result.stderr else 0)
