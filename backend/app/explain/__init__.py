"""Explainability and grounded prompting package (PLAN V5, §6.3)."""

from .explainer import LOW_RRF_THRESHOLD, ExplainLLMClient, explain, templated_explanation
from .models import ExplainCitation, Explanation
from .postcheck import PostCheckResult, extract_cited_chunk_ids, extract_numbers, verify_explanation
from .prompts import SYSTEM_PROMPT, build_explain_prompt

__all__ = [
    "ExplainCitation",
    "ExplainLLMClient",
    "Explanation",
    "LOW_RRF_THRESHOLD",
    "PostCheckResult",
    "SYSTEM_PROMPT",
    "build_explain_prompt",
    "explain",
    "extract_cited_chunk_ids",
    "extract_numbers",
    "templated_explanation",
    "verify_explanation",
]
