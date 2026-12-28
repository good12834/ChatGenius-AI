import subprocess
import re

result = subprocess.run(
    ['python', '-m', 'pytest', 'tests/test_data_research_document.py', '-v'],
    capture_output=True, text=True, cwd=r'C:\Users\goodp\ChatGenius-AI\backend'
)

output = result.stdout + result.stderr

# Find all PASSED and FAILED lines
passed = re.findall(r'tests/.*?PASSED', output)
failed = re.findall(r'tests/.*?FAILED', output)

print('='*60)
print('PASSED:', len(passed))
print('FAILED:', len(failed))
print('='*60)
for p in passed:
    print('  PASS:', p)
print()
for f in failed:
    print('  FAIL:', f)
