"""Native head primitives. See ../AGENTS.md and ../docs/contract.md."""

from torch import nn


def track_scores(head, features):
    if features.ndim != 2 or features.shape[1] != 768 or not len(features):
        raise ValueError("Expected nonempty [blocks,768]")
    return head(features).sigmoid().mean(0)


def masked_loss(scores, targets):
    mask = targets != -1
    if not mask.any():
        raise ValueError("No known labels")
    return nn.functional.binary_cross_entropy(scores[mask], targets[mask].float())


class CustomHead(nn.Linear):
    def __init__(self, classes):
        super().__init__(768, classes)
