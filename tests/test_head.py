import torch

from ml.head import CustomHead, masked_loss, track_scores


def test_pooling():
    h = CustomHead(3)
    x = torch.zeros(4, 768)
    assert torch.allclose(track_scores(h, x), h(x).sigmoid().mean(0))


def test_mask():
    p = torch.tensor([0.8, 0.1], requires_grad=True)
    masked_loss(p, torch.tensor([1, -1])).backward()
    assert p.grad[1] == 0
