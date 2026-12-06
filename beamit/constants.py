"""Shared constants for the JustBeamIt v0 API."""

API_BASE = "https://api.justbeamit.com/v0"
ORIGIN = "https://justbeamit.com"
REFERER = "https://justbeamit.com/"

# Cloudflare (error 1010) blocks the default Python-urllib User-Agent, so we
# present as a normal browser.
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

WAIT_TIMEOUT = 600
DEFAULT_TIMEOUT = 30
