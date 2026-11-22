"""Imported first by every test file. The two word lists (data/answers.txt and data/guesses.txt) are not shipped with the
project: the Coach downloads them on its first run. If they are missing, this downloads them now (needs internet once).
If that fails, the tests are skipped with a plain message instead of failing."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wordle_coach import updater  # noqa: E402

_result = updater.download_missing_lists()
if _result["error"]:
    raise unittest.SkipTest("The word lists are missing and could not be downloaded (" + _result["error"] + "). "
                            "Start Wordle Coach once with internet, or add data/answers.txt and data/guesses.txt by hand.")
