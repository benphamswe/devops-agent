from enum import StrEnum


class ScanStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class ScanMode(StrEnum):
    QUICK = "quick"
    STANDARD = "standard"
    FULL = "full"
