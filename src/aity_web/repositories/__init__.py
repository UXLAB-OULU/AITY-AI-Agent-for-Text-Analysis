"""Repository interfaces, the unit of work and in-memory fakes that services depend on."""

from aity_web.repositories.base import (
    DEFAULT_PAGE_SIZE,
    UNSET,
    AnalysisRepository,
    ComparisonRepository,
    ConflictError,
    CredentialRepository,
    DocumentRepository,
    NotFoundError,
    RepositoryError,
    SessionRepository,
    SynthesisRepository,
    UnitOfWork,
    Unset,
    UserRepository,
)

__all__ = [
    "DEFAULT_PAGE_SIZE",
    "UNSET",
    "AnalysisRepository",
    "ComparisonRepository",
    "ConflictError",
    "CredentialRepository",
    "DocumentRepository",
    "NotFoundError",
    "RepositoryError",
    "SessionRepository",
    "SynthesisRepository",
    "UnitOfWork",
    "Unset",
    "UserRepository",
]
