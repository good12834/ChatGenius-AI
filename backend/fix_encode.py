#!/usr/bin/env python
import os
os.chdir(r'C:\Users\goodp\ChatGenius-AI\backend')

with open('tests/test_data_research_document.py', 'r') as f:
    content = f.read()

# Replace .encode("latin-1") after pdf.output(name="") - remove the encode call
content = content.replace('pdf.output(name="").encode("latin-1")', 'pdf.output(name="")')

with open('tests/test_data_research_document.py', 'w') as f:
    f.write(content)
print('Fixed .encode calls')