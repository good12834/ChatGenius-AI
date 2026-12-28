#!/usr/bin/env python
import os
os.chdir(r'C:\Users\goodp\ChatGenius-AI\backend')

with open('tests/test_excel_research_pdf.py', 'rb') as f:
    content = f.read()

# Find the triple-quoted string with "Foreign"
target = b'"""Foreign'
pos = content.find(target)
if pos >= 0:
    print('Found at position', pos)
    print('Context (200 bytes):')
    ctx = content[pos:pos+200]
    # Print each byte's repr
    for i, b in enumerate(ctx):
        if b >= 0x20 and b < 0x7f:
            print('  %d: %s (0x%02x)' % (i, chr(b), b))
        else:
            print('  %d: 0x%02x' % (i, b))