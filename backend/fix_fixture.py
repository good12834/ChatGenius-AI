#!/usr/bin/env python
"""Fix the fixture reference in test_full_workflow_all_agents_complete."""
with open('tests/test_data_research_document.py', 'r') as f:
    content = f.read()

# Replace the fixture knowledge_base_id reference
old = '                fixture["knowledge_base_id"],\n            )'
new = '            None,  # no knowledge base in this test\n            )'

new_content = content.replace(old, new)
if new_content == content:
    print("Pattern not found, trying alternative...")
    # Try with different whitespace
    old2 = 'fixture[\"knowledge_base_id\"],'
    new2 = 'None,  # no knowledge base in this test'
    new_content = content.replace(old2, new2)

with open('tests/test_data_research_document.py', 'w') as f:
    f.write(new_content)
print("Done")
