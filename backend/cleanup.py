#!/usr/bin/env python
with open('tests/test_data_research_document.py', 'r') as f:
    lines = f.readlines()

# Remove the leftover '''''' on line 18 (index 17)
new_lines = []
for i, line in enumerate(lines):
    # Skip the '''''' empty string line (index 17, which is line 18)
    if i == 17 and line.strip() == '""""""':
        print('Skipping leftover line 18')
        continue
    new_lines.append(line)

with open('tests/test_data_research_document.py', 'w') as f:
    f.writelines(new_lines)
print('Done - cleaned up leftover')