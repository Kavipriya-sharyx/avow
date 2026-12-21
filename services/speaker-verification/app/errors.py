"""One error type for everything the caller can fix. Sent as {error, detail}."""


class ServiceError(Exception):
    def __init__(self, status: int, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.status = status
        self.code = code
        self.detail = detail
