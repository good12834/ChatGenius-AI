#!/usr/bin/env python
import os

path = r'C:\Users\goodp\ChatGenius-AI\backend\tests\test_excel_research_pdf.py'

with open(path, 'r') as f:
    content = f.read()

# The env vars are inside the docstring need to move them outside
# The docstring is: """Phase 12.7.5.3: Excel → Research → PDF Integration Tests.
# ... content ...
# """
# Lines 10-12 have the env vars inside the docstring

# Find and replace the docstring section
# The docstring starts with '\"\"\"Phase 12.7.5.3' and ends with '''

# Strategy: Replace the env vars that are inside the docstring content
# with ones outside the docstring

# The current structure has:
# Line 1-12: docstring with env vars inside
# Line 13: blank
# Line 14: import csv

# I need to move the env vars from inside the docstring to after the docstring

# Find the docstring closing '''''
close_triple = content.find("\"\"\"", content.find('\"\"\"Phase')) 
# Actually, the docstring starts with '''Phase and ends with ''' 

# Let me just find the env vars and move them
# The env vars are on lines 10-12

# New approach: just add the env vars after the docstring and remove them from inside
# The docstring ends with ''' on its own line

# Find the position of the closing '''
docstring_close = content.find("\"\"\"", 100)  # After the opening
# Actually, let me just do a simple string replace

# The docstring content has the env vars. I'll replace the whole docstring section.
# But that's complex. Let me just add the env vars after the docstring.

# Find where the docstring ends (the closing triple quotes)
# The docstring starts at line 1 with '''Phase
# Let me find the second occurrence of ''' which should be the close

first_triple = content.find('\"\"\"Phase')
second_triple = content.find('\"\"\"', first_triple + 3)

# Everything between first_triple and second_triple is the docstring content
# The env vars are inside this section

# I'll just add the env vars after the docstring and remove them from inside
# The structure is:
# """Phase...\ncontent...\n"""
# I need to change it to:
# """Phase...\ncontent...\n"""\n\nos.environ[...]

# Actually, looking at the file, the env vars are on lines 10-12 INSIDE the docstring.
# The docstring spans lines 1-12.

# Let me just replace the specific env var lines inside the docstring
# and add them after the docstring

# Old: the env vars inside the docstring (lines 10-12)
old_inside = 'os.environ[\"RATE_LIMIT_DAILY\"] = \"100000 per day\"\\nos.environ[\"RATE_LIMIT_HOURLY\"] = \"10000 per hour\"\\n'

# New: remove from inside, add after docstring
# First, remove the env vars from line 10-12 area
# The docstring ends with ''' on line 12

# Let me just find and replace the specific pattern
# Looking for the env vars assignment inside the docstring

# Actually, let me take a simpler approach: just add the env vars after the docstring
# and comment out or remove them from inside

# The docstring ends with triple-quote. After that, there's a blank line, then imports.

# Let me find the ''' that closes the docstring and add the env vars after it

# Find ''' that closes the docstring
# Pattern: the docstring starts with '''Phase and ends with just '''

# I'll search for the pattern where the docstring ends
import re
# Split on the docstring
parts = content.split('\"\"\"Phase', 1)
if len(parts) == 2:
    # parts[0] is before the docstring
    # parts[1] is the docstring content starting with 'Phase'
    # Find the closing '''
    close_idx = parts[1].find('\"\"\"')
    if close_idx >= 0:
        docstring_content = parts[1][:close_idx+3]  # Include the closing '''
        remaining = parts[1][close_idx+3:]
        
        # Now check if the env vars are in the docstring content
        if 'os.environ' in docstring_content:
            # Remove the env vars from the docstring
            # The env vars are: os.environ["RATE_LIMIT_DAILY"] = "100000 per day"\nos.environ["RATE_LIMIT_HOURLY"] = "10000 per hour"
            new_docstring = docstring_content.replace(
                'os.environ[\"RATE_LIMIT_DAILY\"] = \"100000 per day\"\\nos.environ[\"RATE_LIMIT_HOURLY\"] = \"10000 per hour\"\\n',
                ''
            )
            
            # Add the env vars after the docstring
            new_remaining = 'os.environ[\"RATE_LIMIT_DAILY\"] = \"100000 per day\"\\nos.environ[\"RATE_LIMIT_HOURLY\"] = \"10000 per hour\"\\n\\n' + remaining
            
            # Reconstruct the file
            new_content = parts[0] + '\"\"\"Phase' + new_docstring + '\"\"\"' + new_remaining
            
            with open(path, 'w') as f:
                f.write(new_content)
            print('Fixed env var position in Excel test file')
        else:
            print('No env vars inside docstring')
    else:
        print('Could not find closing triple quote')
else:
    print('Could not find docstring start')