"""Application errors. Every one maps to a structured API response."""


class ProvenQueryError(Exception):
    code = "internal_error"
    status = 500

    def __init__(self, message: str, **detail: object) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail


class UnsafeSQL(ProvenQueryError):
    code = "unsafe_sql"
    status = 422


class NotFound(ProvenQueryError):
    code = "not_found"
    status = 404


class Conflict(ProvenQueryError):
    code = "conflict"
    status = 409


class SourceError(ProvenQueryError):
    code = "source_error"
    status = 422


class ExperimentTimeout(ProvenQueryError):
    code = "experiment_timeout"
    status = 504


class Cancelled(ProvenQueryError):
    code = "cancelled"
    status = 409


class LLMError(ProvenQueryError):
    code = "llm_error"
    status = 502
