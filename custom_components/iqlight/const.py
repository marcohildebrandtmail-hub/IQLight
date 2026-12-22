"""Constants for the IQLight integration."""

DOMAIN = "iqlight"
NAME = "IQLight"
VERSION = "0.34.0"
PANEL_WEBCOMPONENT = f"iqlight-panel-{VERSION.replace('.', '-')}"
STORAGE_VERSION = 1
# Bump to add new starter modes to existing installations once.
SEED_VERSION = 4

PLATFORMS: list[str] = ["select", "binary_sensor", "sensor", "switch", "light", "scene"]

NORMAL_PROFILE_ID = "normal"
FREE_DESIGN_PROFILE_ID = "free_design"

SUPPORTED_ITEM_DOMAINS = ("light", "switch", "select", "input_select", "scene")

DEFAULT_TRANSITION = 1.0
MAX_UNDO_ITEMS = 250
