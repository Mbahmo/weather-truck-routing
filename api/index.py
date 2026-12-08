"""Vercel Python entry point: serves the Django app for every /api/* request."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from truckroute.wsgi import application as app  # noqa: E402
