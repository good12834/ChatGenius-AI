#!/usr/bin/env python
with open('tests/test_data_research_document.py', 'r') as f:
    content = f.read()

# Replace the partial completeness check section
old = """        # Verify partial completeness flag
        metadata = data.get('metadata', {})
        assert 'completeness' in metadata, 'Metadata should contain completeness'
        # With failed dependencies, completeness should indicate partial status
        assert metadata['completeness'] in ('partial', 'unknown', None), (
            f'Completeness should be partial/unknown when dependencies fail, got: {metadata["completeness"]}'
        )"""

new = """        # Verify partial completeness flag
        assert 'completeness' in data, 'Data should contain completeness'
        # With failed dependencies, completeness should indicate partial status
        assert data['completeness'] in ('partial', 'unknown', None), (
            f'Completeness should be partial/unknown when dependencies fail, got: {data["completeness"]}'
        )"""

new_content = content.replace(old, new)
with open('tests/test_data_research_document.py', 'w') as f:
    f.write(new_content)
print('Fixed test_failed_dependencies_prevent_downstream')