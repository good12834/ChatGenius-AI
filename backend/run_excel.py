#!/usr/bin/env python
import os
import sys

backend_dir = r'C:\Users\goodp\ChatGenius-AI\backend'
os.chdir(backend_dir)

sys.path.insert(0, backend_dir)

import pytest
sys.exit(pytest.main(['tests/test_excel_research_pdf.py', '-v']))