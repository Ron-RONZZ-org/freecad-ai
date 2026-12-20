"""Compatibility facade for the drawing tool package.

The implementation lives in :mod:`freecad_ai.tools.drawing`.  Import from
there in new code; this module keeps the historical import path working.
"""

from .drawing import *  # noqa: F401,F403
from .drawing import __all__  # noqa: F401
