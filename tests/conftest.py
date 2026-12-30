import os
import sys
import tempfile

# Keep tests away from the real data folder (settings, team, session logs).
os.environ["MINDSPACE_DATA"] = tempfile.mkdtemp(prefix="mindspace-test-")

# Tests that talk to one system's own frameworks.
collect_ignore = ["test_windows_live.py"] if sys.platform != "win32" else ["test_guard.py", "test_mac_ax.py"]
