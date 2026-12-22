import torch

from ml.head import CustomHead, masked_loss, track_scores
from ml.pipeline import answer_weights


def test_pooling():
    h = CustomHead(3)
    x = torch.zeros(4, 768)
    assert torch.allclose(track_scores(h, x), h(x).sigmoid().mean(0))


def test_mask():
    p = torch.tensor([0.8, 0.1], requires_grad=True)
    masked_loss(p, torch.tensor([1, -1])).backward()
    assert p.grad[1] == 0


def test_answers_of_one_genre_have_equal_weight():
    rows = [(None, torch.tensor([y, -1])) for y in (0, 0, 0, 1)]
    weights = answer_weights(rows)
    torch.testing.assert_close(weights[:, 0], torch.tensor([4 / 6, 2.0]))
    p = torch.tensor([0.5, 0.5], requires_grad=True)
    masked_loss(p, torch.tensor([1, -1]), weights).backward()
    torch.testing.assert_close(p.grad, torch.tensor([-4.0, 0.0]))
