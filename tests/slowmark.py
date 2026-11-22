"""Marks the slowest tests. Set the environment variable WC_QUICK=1 to skip them (the rest of the suite is much quicker)."""
import os
import unittest

slow = unittest.skipIf(os.environ.get("WC_QUICK") == "1", "slow test (skipped because WC_QUICK=1)")
