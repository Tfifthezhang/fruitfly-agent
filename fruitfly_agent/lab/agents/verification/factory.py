"""Owner composition for task-verification."""
from .methods.evidence_based.algorithm import install as install_evidence
from .methods.model_review.algorithm import review


def install(state, context, parameters):
    return install_evidence(state, context, parameters, review if parameters['model_review'] else None)

__all__ = ["install"]
