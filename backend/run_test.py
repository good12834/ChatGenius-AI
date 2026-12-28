#!/usr/bin/env python
import os
import sys

# Change to the backend directory
backend_dir = r'C:\Users\goodp\ChatGenius-AI\backend'
os.chdir(backend_dir)

sys.path.insert(0, backend_dir)

import pytest

# Run all tests in the file
sys.exit(pytest.main(['tests/test_data_research_document.py', '-v']))