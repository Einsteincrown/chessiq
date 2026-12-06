class UpstreamError(Exception):
    def __init__(self, message: str, status_code: int = 502, retry_after: int | None = None):
        self.message = message
        self.status_code = status_code
        self.retry_after = retry_after
        super().__init__(message)


class SnapshotNotFound(Exception):
    pass
