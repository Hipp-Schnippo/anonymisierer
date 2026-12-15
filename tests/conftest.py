# -*- coding: utf-8 -*-
"""Gemeinsame Test-Hilfen. Alle Testdaten sind ERFUNDEN."""

import os
import sys

# Die Module liegen flach im Wurzelordner, nicht als Paket.
WURZEL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if WURZEL not in sys.path:
    sys.path.insert(0, WURZEL)
