"""Domain errors shared by the API layer and services."""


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
