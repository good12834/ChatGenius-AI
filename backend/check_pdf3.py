#!/usr/bin/env python
from fpdf import FPDF
# Try different methods of adding text
pdf = FPDF()
pdf.add_page()
pdf.set_font('helvetica', size=12)

# Method 1: cell
pdf.cell(0, 10, 'Solar energy adoption grew 8% globally in 2024.', align='C')

# Method 2: write (different from cell)
pdf.write(10, 'Solar energy adoption grew 8% globally in 2024.')

pdf_bytes = pdf.output(name='')
ba = pdf_bytes
the_bytes = bytes(ba)
text_decoded = the_bytes.decode('latin-1', errors='replace')
print('Method 1 (cell) + Method 2 (write):')
print('PDF starts with %PDF-:', the_bytes.startswith(b'%PDF-'))
# Check for Solar/solar
if b'Solar' in the_bytes:
    print('Found b"Solar" in bytes')
if b'solar' in the_bytes:
    print('Found b"solar" in bytes')
if 'Solar' in text_decoded:
    print('Found Solar in decoded text')
if 'solar' in text_decoded.lower():
    print('Found solar in decoded text lower')
# Print relevant portion
import re
# Find text-like content
matches = re.findall(r'\(([^)]{3,30})\)', text_decoded)
solar_matches = [m for m in matches if 'Solar' in m or 'solar' in m.lower()]
print(f'Found {len(solar_matches)} string matches with Solar/solar')
for m in solar_matches[:5]:
    print(f'  String: {m}')