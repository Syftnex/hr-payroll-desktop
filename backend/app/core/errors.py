"""Domain errors shared by the API layer and services.

Moved verbatim from ``app.api.deps`` (which re-exports these names)
so services can raise the same errors without importing the API
layer. The exception handler in ``app.main`` is unchanged.
"""


class DomainError(Exception):
    def __init__(self, status: int, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail


def not_found(what: str = "Resource") -> DomainError:
    return DomainError(404, "not_found", f"{what} not found")


def conflict(detail: str, code: str = "conflict") -> DomainError:
    return DomainError(409, code, detail)
