"""Start the screen-light sync without a console window."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from silva.lights.stay_on import main

main()
