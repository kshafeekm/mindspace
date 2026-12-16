import os
import tempfile

# Keep tests away from the real data folder (settings, team, session logs).
os.environ["MINDSPACE_DATA"] = tempfile.mkdtemp(prefix="mindspace-test-")
