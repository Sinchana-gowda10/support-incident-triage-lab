class ApiError(Exception):
    """Error with an HTTP status and a stable machine-readable error code."""

    def __init__(self, status: int, error_code: str, message: str):
        super().__init__(message)
        self.status = status
        self.error_code = error_code
        self.message = message
