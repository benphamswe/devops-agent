class FindingNotFoundError(Exception):
    def __init__(self, finding_id: int):
        super().__init__(f"Finding {finding_id} not found")
        self.finding_id = finding_id


class PentestScanNotFoundError(Exception):
    def __init__(self, scan_id: str):
        super().__init__(f"PentestScan {scan_id} not found")
        self.scan_id = scan_id


class DuplicateFindingError(Exception):
    """Raised when a finding with the same dedup_hash already exists."""
