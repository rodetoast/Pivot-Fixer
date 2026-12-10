"""Shared display branding; not an install or application identifier."""
from pathlib import Path


PRODUCT_NAME = "Sprite Pivot"
_ASSETS = Path(__file__).resolve().parent / "assets" / "product"
PRODUCT_PNG = _ASSETS / "sprite-pivot.png"
PRODUCT_ICO = _ASSETS / "sprite-pivot.ico"
