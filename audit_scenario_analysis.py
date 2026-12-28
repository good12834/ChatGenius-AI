#!/usr/bin/env python
"""Audit 1: Analyze 16 partially verified scenarios."""

import sys
sys.path.insert(0, r'C:\Users\goodp\ChatGenius-AI\backend')
exec(open(r'backend\scenario_reconciliation_matrix.py').read())

# Print partial verification entries
print("=== AUDIT 1: 16 Partially Verified Scenarios ===\n")
partial_scenarios = [e for e in MATRIX if e['classification'] == 'Partially verified']
print(f"Total partially verified: {len(partial_scenarios)}\n")

for entry in partial_scenarios:
    print(f"Scenario {entry['id']}: {entry['requirement']}")
    print(f"  test_file: {entry['test_file']}")
    print(f"  test_function: {entry['test_function']}")
    print(f"  invokes_production_code: {entry['invokes_production_code']}")
    print(f"  uses_mocks_patches: {entry['uses_mocks_patches']}")
    print(f"  observed_result: {entry['observed_result']}")
    print(f"  evidence_location: {entry['evidence_location']}")
    print(f"  remaining_gap: {entry['remaining_gap']}")
    print()

# Categorize the gaps
print("=== GAP ANALYSIS ===\n")

# Group by gap type
gap_types = {}
for entry in partial_scenarios:
    gap = entry['remaining_gap'] or 'no gap described'
    key = gap.split('.')[0]  # First sentence
    if key not in gap_types:
        gap_types[key] = []
    gap_types[key].append(entry['id'])

for gap_key, scenarios in gap_types.items():
    print(f"Gap theme '{gap_key[:50]}': scenarios {scenarios}")

print("\n=== PRODUCTION CODE INVOKE STATUS ===")
no_production = [e['id'] for e in partial_scenarios if e['invokes_production_code'] == False]
with_production = [e['id'] for e in partial_scenarios if e['invokes_production_code'] == True]
print(f"Do not invoke production code: {no_production}")
print(f"Invoke production code: {with_production}")

print("\n=== MOCKS/PATCHES STATUS ===")
uses_mocks = [e['id'] for e in partial_scenarios if e['uses_mocks_patches'] == True]
no_mocks = [e['id'] for e in partial_scenarios if e['uses_mocks_patches'] == False]
print(f"Use mocks/patches: {uses_mocks}")
print(f"Do not use mocks/patches: {no_mocks}")