"""Make ``services/scanner`` importable as the package root for every test run.

Tests import ``app.*`` directly, so the service directory has to be on
``sys.path`` no matter which working directory pytest was invoked from.
"""

from __future__ import annotations

import sys
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parent

if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))
