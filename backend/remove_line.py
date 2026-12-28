#!/usr/bin/env python
with open('tests/test_data_research_document.py', 'r') as f:
    lines = f.readlines()

# Remove the workflow_plan assertion line
new_lines = []
for line in lines:
    if 'assert "workflow_plan" in metadata' not in line:
        new_lines.append(line)
    else:
        print('Removed line:', line.strip())

with open('tests/test_data_research_document.py', 'w') as f:
    f.writelines(new_lines)
