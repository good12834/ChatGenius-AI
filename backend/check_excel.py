#!/usr/bin/env python
with open(r'C:\Users\goodp\ChatGenius-AI\backend\tests\test_excel_research_pdf.py', 'r') as f:
    content = f.read()
    if 'FPDF' in content:
        print('FPDF found in Excel test file')
    # Just count pdf.output occurrences
    count = content.count('pdf.output')
    print(f'pdf.output count: {count}')
    # Check for dest parameter
    if 'dest=' in content:
        print('dest= parameter found')
    # Check for name parameter
    if 'name=' in content:
        print('name= parameter found')