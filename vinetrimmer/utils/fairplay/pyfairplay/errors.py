"""Public errors for protocol operations."""


class FairPlayError(RuntimeError):
    """Base exception raised by this package."""


class CanonicalError(FairPlayError):
    """A session operation failed at the recorded protocol stage and status."""

    def __init__(self, operation: str, stage: int, status: int):
        self.operation = operation
        self.stage = stage
        self.status = status
        super().__init__(f"{operation} failed (Python stage {stage}, status {status})")


Error = CanonicalError
