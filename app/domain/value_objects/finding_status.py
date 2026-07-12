from enum import StrEnum


class FindingStatus(StrEnum):
    PENDING_REVIEW = "pending_review"
    AI_ANALYZED = "ai_analyzed"
    APPROVED = "approved"
    REVOKED = "revoked"


class FixStatus(StrEnum):
    PR_OPEN = "pr_open"
    PR_MERGED = "pr_merged"
    PR_CLOSED = "pr_closed"
    VERIFIED_RESOLVED = "verified_resolved"
    STILL_PRESENT = "still_present"
    VERIFICATION_FAILED = "verification_failed"


class TriageVerdict(StrEnum):
    LIKELY_TRUE_POSITIVE = "likely_true_positive"
    LIKELY_FALSE_POSITIVE = "likely_false_positive"
    UNCERTAIN = "uncertain"
