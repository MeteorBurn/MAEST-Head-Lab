"""Native head primitives. See ../AGENTS.md and ../docs/contract.md."""

from torch import nn


def track_scores(head, features):
    if features.ndim != 2 or features.shape[1] != 768 or not len(features):
        raise ValueError("Expected nonempty [blocks,768]")
    return head(features).sigmoid().mean(0)


def masked_loss(scores, targets, weights=None):
    """`weights` is [2, genres], the weight of an answer "no" and "yes"."""
    mask = targets != -1
    if not mask.any():
        raise ValueError("No known labels")
    known = targets[mask]
    if weights is not None:
        weights = weights[known, mask.nonzero().flatten()]
    return nn.functional.binary_cross_entropy(scores[mask], known.float(), weights)


class CustomHead(nn.Linear):
    def __init__(self, classes):
        super().__init__(768, classes)
