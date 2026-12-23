import sys
from pathlib import Path
from unittest.mock import Mock

import prometheus_client

# Importing the agent's modules starts the metrics server on port 9000.
# Replace it with a fake before any test file imports them.
prometheus_client.start_http_server = Mock()

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
