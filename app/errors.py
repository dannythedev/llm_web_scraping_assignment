"""All the errors the API can return, in one place."""

# code: (HTTP status, is it worth trying again?)
ERROR_TYPES = {
    "INVALID_REQUEST": (400, False),
    "SOURCE_NOT_SUPPORTED": (400, False),
    "TARGET_BLOCKED": (502, True),        # Gemini refused us; a fresh session sometimes gets through
    "TARGET_RATE_LIMITED": (429, True),   # too many requests; waiting can help
    "TARGET_TIMEOUT": (504, True),        # Gemini was too slow or never answered
    "TARGET_ERROR": (502, True),          # Gemini failed or dropped the connection; a fresh session can work
    "TARGET_CHANGED": (502, False),       # the page loaded, but we don't recognise its design
    "INTERNAL_ERROR": (500, False),
}


class ApiError(Exception):
    """An error with a known cause. main.py turns it into the JSON error response."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status, self.retryable = ERROR_TYPES[code]
