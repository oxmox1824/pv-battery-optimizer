"""Laedt die Module der Integration ohne das Paket-__init__ (kein Home Assistant noetig)."""

import importlib
import sys
import types
from pathlib import Path

PACKAGE = "pvbo"
PACKAGE_DIR = Path(__file__).resolve().parent.parent / "custom_components" / "pv_battery_optimizer"

if PACKAGE not in sys.modules:
    package = types.ModuleType(PACKAGE)
    package.__path__ = [str(PACKAGE_DIR)]
    sys.modules[PACKAGE] = package

energy_model = importlib.import_module(f"{PACKAGE}.energy_model")
models = importlib.import_module(f"{PACKAGE}.models")
const = importlib.import_module(f"{PACKAGE}.const")
settings = importlib.import_module(f"{PACKAGE}.settings")
