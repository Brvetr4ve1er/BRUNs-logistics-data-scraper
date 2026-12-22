"""Settings for pytest: development mode and a throw-away data folder."""
import os
import tempfile

os.environ["HUB_DEV"] = "1"
os.environ["HUB_DATA"] = tempfile.mkdtemp(prefix="hub-test-")
os.environ.pop("HUB_HOST", None)

from .settings import *  # noqa: E402, F403
