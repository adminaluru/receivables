"""Domain errors raised by the service layer.

Services know nothing about HTTP; `app.main` registers one handler that maps these to
status codes. The same services can therefore be reused by a CLI, a worker, or an agent.
"""


class DomainError(Exception):
    status_code = 400

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotFound(DomainError):
    status_code = 404


class Conflict(DomainError):
    status_code = 409


class Unauthorized(DomainError):
    status_code = 401


class Forbidden(DomainError):
    status_code = 403


class InvalidInput(DomainError):
    status_code = 400


class PayloadTooLarge(DomainError):
    status_code = 413


class UnsupportedMedia(DomainError):
    status_code = 415


class TooManyRequests(DomainError):
    status_code = 429


class ServiceUnavailable(DomainError):
    """Something the action depends on (e.g. email) isn't set up on this server."""
    status_code = 503
