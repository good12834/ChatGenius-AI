#!/usr/bin/env python
import os

path = r'C:\Users\goodp\ChatGenius-AI\backend\tests\test_excel_research_pdf.py'

with open(path, 'rb') as f:
    content = f.read()

# Check for arrow
if b'\xe2\x86\x92' in content:
    print('Arrow present - replacing')
    # Replace the arrow bytes with 'to'
    new_content = content.replace(b'\xe2\x86\x92', b'to')
    with open(path, 'wb') as f:
        f.write(new_content)
    print('Replaced arrow with to')
else:
    print('No arrow found')
"