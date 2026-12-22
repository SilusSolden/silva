"""Double-click to start Silva with only her screen showing (no black console window).
.pyw files run with pythonw, which has no window of its own.
If Silva is already running, this brings her screen to the front instead."""

import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from silva.launch import launch_or_show  # noqa: E402

launch_or_show()
