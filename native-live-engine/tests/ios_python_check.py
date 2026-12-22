"""Executed by ios_python_host inside a Simulator: ctypes on iOS CPython.

Loads the framework with the server's own adapter, then repeats the ordinary
ABI check of scripts/check_abi.py in the same process.
"""
import json
from pathlib import Path
import sys
from types import SimpleNamespace

# CPython 3.13 for iOS sends both streams to the Apple system log during its
# initialization. Return to the pipes of simctl spawn before any check, so that
# the report and a traceback reach the caller.
sys.stdout, sys.stderr = sys.__stdout__, sys.__stderr__

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_abi
from idoly_local.live_engine import DeferredLiveEngine

library = Path(sys.argv[1])
engine = DeferredLiveEngine(library)
assert engine.status()["state"] == "not_loaded" and engine.status()["included"]
checked = engine.check()
assert checked == {"included": True, "state": "loaded", "verified": True, "reason": None}, checked
# platform.system() asks UIKit for the device name; a spawned tool has no UIKit.
check_abi.platform = SimpleNamespace(system=lambda: sys.platform, machine=lambda: sys.implementation._multiarch)
report = check_abi.check_abi(library)
print(json.dumps({"schema": 1, "ok": report["ok"], "python": sys.version.split()[0], "platform": report["platform"],
                  "machine": report["machine"], "abi_version": report["abi_version"],
                  "invalid_cases": len(report["invalid_cases"]), "parallel_invalid_calls": report["parallel_invalid_calls"],
                  "server_adapter_check": checked, "full_simulation_tested": False}))
