"""Keep google-colab-cli runtime metadata away from its global store."""
from colab_cli.state import StateStore as _StateStore
from settings import get_data_dir


class StateStore(_StateStore):
    def __init__(self):
        super().__init__(str(get_data_dir() / "sessions.json"))
