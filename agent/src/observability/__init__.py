# Importing server starts the metrics server, so keep it even if it looks unused.
from . import metrics, server  # noqa: F401
