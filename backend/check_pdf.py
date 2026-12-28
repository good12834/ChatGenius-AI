import os
from pypdf import PdfReader

pdf_path = r'C:\Users\goodp\ChatGenius-AI\backend\private_reports\1762\agent-report-6c8863b046b844a08821b677adb73af6.pdf'
reader = PdfReader(pdf_path)
text = '\n'.join(page.extract_text() or '' for page in reader.pages)
print(f'Pages: {len(reader.pages)}')

# Check for key terms
text_lower = text.lower()
keys = ['solar', 'research', 'adoption', 'data', 'csv', 'summary']
for k in keys:
    found = k in text_lower
    print(f'  "{k}" found: {found}')

# Print first 500 chars readable
try:
    readable = text.encode('utf-8')[:500].decode('utf-8', errors='replace')
    print(f'\\nFirst 500 chars: {readable}')
except:
    print('\\nCould not decode first 500 chars')
