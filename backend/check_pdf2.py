#!/usr/bin/env python
from fpdf import FPDF
pdf = FPDF()
pdf.add_page()
pdf.set_font('helvetica', size=12)
pdf.cell(0, 10, 'Solar energy adoption grew 8% globally in 2024.', align='C')
pdf_bytes = pdf.output(name='')
ba = pdf_bytes
the_bytes = bytes(ba)
text_decoded = the_bytes.decode('latin-1', errors='replace')
print('PDF starts with %PDF-:', the_bytes.startswith(b'%PDF-'))
print('First 100 chars decoded:', text_decoded[:100])
# Print the full decoded text
print('Full decoded text length:', len(text_decoded))
# Let's look for any alphabetic sequences
import re
# Find all word sequences
words = re.findall(r'[A-Za-z][A-Za-z0-9]{2,}', text_decoded)
solar_words = [w for w in words if 'Solar' in w or 'solar' in w.lower()]
print(f'Words containing Solar/solar: {solar_words[:10]}')
# Look for '8%' or '8 percent'
eight_words = [w for w in words if '8%' in w or '8 percent' in w.lower()]
print(f'Words with 8%/8 percent: {eight_words[:10]}')
# Just print the first 500 chars for manual inspection
print('First 500 chars:')
print(text_decoded[:500])