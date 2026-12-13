"""Kit para usar a Mi Band 6 como periferico BLE programavel."""
from .client import MiBand6, find_band, load_key, AuthError  # noqa: F401
from . import protocol  # noqa: F401
__version__ = "0.1.0"
