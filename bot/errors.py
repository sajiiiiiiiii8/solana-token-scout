class UserFacingError(Exception):
    """A message that is safe to show in Telegram."""


class NotFound(UserFacingError):
    pass


class RpcError(Exception):
    """Public Solana RPC failure. The message is shown to the chat."""


class ApiError(Exception):
    def __init__(self, status: int, message: str, url: str = ""):
        self.status = status
        self.message = (message or "").strip()[:300]
        self.url = url
        super().__init__(self.message or f"HTTP {status}")
