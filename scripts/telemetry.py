"""Kept so serve.sh, ./u and muscle memory keep working.

The program lives in scripts/ugotd/: state, actuators, sensors, session, httpapi.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ugotd.__main__ import main

main()
