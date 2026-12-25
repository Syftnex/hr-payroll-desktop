"""Company lookup shared by routes and services.

``require_company`` moved verbatim from ``app.api.deps`` (which
re-exports it) so payroll services need not import the API layer.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import DomainError
from app.db.models import Company


def require_company(session: Session) -> Company:
    company = session.scalar(select(Company).order_by(Company.id))
    if company is None:
        raise DomainError(409, "setup_incomplete", "Setup has not been completed")
    return company
