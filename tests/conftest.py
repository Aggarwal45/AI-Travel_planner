# pytest runs this file before any test.
# It forces mock mode, so tests never call a real API, even if .env says
# MOCK_MODE=false. It must be set before app/config.py is imported.

import os

os.environ["MOCK_MODE"] = "true"
