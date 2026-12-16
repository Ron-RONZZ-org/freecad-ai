"""FreeCAD AI — AI assistant workbench for FreeCAD."""

import time as _time

__version__ = "0.35.0-alpha"

# When this package was loaded into the running process. A source file mtime
# newer than this means the workbench was updated on disk while the old code
# is still loaded (e.g. git pull without restarting FreeCAD); see
# freecad_ai.core.staleness.
LOADED_AT = _time.time()
