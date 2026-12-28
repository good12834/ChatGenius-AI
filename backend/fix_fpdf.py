#!/usr/bin/env python
import os
os.chdir(r'C:\Users\goodp\ChatGenius-AI\backend')

with open('tests/test_data_research_document.py', 'r') as f:
    content = f.read()

# Replace pdf.output(dest="S") with pdf.output(name="")
content = content.replace('pdf.output(dest="S")', 'pdf.output(name="")')
# Also handle single quotes
content = content.replace("pdf.output(dest='S')", "pdf.output(name='')")

with open('tests/test_data_research_document.py', 'w') as f:
    f.write(content)
print('Fixed FPDF output parameter - 3 occurrences')