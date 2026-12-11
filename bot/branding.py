"""Owner credit and the default name shown in chat."""

OWNER_HANDLE = "sajiiiiiiii8"
OWNER_URL = f"https://x.com/{OWNER_HANDLE}"
HACKATHON_CREDIT = (
    f"Built by {OWNER_HANDLE} for the CoinGecko × Superteam Long Tail hackathon"
)
DEFAULT_DISPLAY_NAME = "Solana Token Scout"
DATA_ATTRIBUTION = "Data by CoinGecko API"
POWERED_BY = "Market data powered by CoinGecko API."
DISCLAIMER = (
    "Not financial advice. This bot does not predict prices. "
    "Figures can be delayed, incomplete, or wrong."
)


def credit_html() -> str:
    """One footer line. The handle is a link and the rest of the sentence is plain text."""
    link = f'<a href="{OWNER_URL}">{OWNER_HANDLE}</a>'
    return HACKATHON_CREDIT.replace(OWNER_HANDLE, link, 1)
