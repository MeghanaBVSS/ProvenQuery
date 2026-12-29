"""Application errors. Every one maps to a structured API response."""


class QueryPilotError(Exception):
    code = "internal_error"
    status = 500

    def __init__(self, message: str, **detail: object) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail


class UnsafeSQL(QueryPilotError):
    code = "unsafe_sql"
    status = 422


class NotFound(QueryPilotError):
    code = "not_found"
    status = 404


class Conflict(QueryPilotError):
    code = "conflict"
    status = 409


class SourceError(QueryPilotError):
    code = "source_error"
    status = 422


class ExperimentTimeout(QueryPilotError):
    code = "experiment_timeout"
    status = 504


class Cancelled(QueryPilotError):
    code = "cancelled"
    status = 409


class LLMError(QueryPilotError):
    code = "llm_error"
    status = 502
