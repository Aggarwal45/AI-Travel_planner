# pytest runs this file before any test.
# It forces mock mode, so tests never call a real API, even if .env says
# MOCK_MODE=false. It must be set before app/config.py is imported.

import os

os.environ["MOCK_MODE"] = "true"
# Without this, fake replies from the tests could be saved in the real LLM cache.
os.environ["LLM_CACHE"] = "false"
os.environ["LLM_REPLAY"] = "off"
# Without a key, a test that forgets the fake LLM fails instead of using a real request.
os.environ["LLM_API_KEY"] = ""
