"""金句逐字校验、去重与原文时间戳定位。"""

from .dedupe import char_jaccard
from .model import ExistingQuote, QuoteCandidate, Segment, Transcript, Verdict, VerifiedQuote
from .normalize import FILLER_WORDS, normalize, normalize_with_map
from .verify import WINDOW_RADIUS, verify_candidates, verify_quote

__all__ = [
    "FILLER_WORDS",
    "WINDOW_RADIUS",
    "ExistingQuote",
    "QuoteCandidate",
    "Segment",
    "Transcript",
    "Verdict",
    "VerifiedQuote",
    "char_jaccard",
    "normalize",
    "normalize_with_map",
    "verify_candidates",
    "verify_quote",
]
