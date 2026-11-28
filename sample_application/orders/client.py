import httpx


def internal_client(base_url: str) -> httpx.Client:
    """Caller owns the client lifetime. Use the synthetic service in this demo."""
    return httpx.Client(base_url=base_url, timeout=3)
