import torch
from torch import nn

from ml.head import CustomHead
from ml.native import classify, extract, merge


class FakeMAEST(nn.Module):
    def __init__(self):
        super().__init__()
        self.head = nn.Sequential(nn.LayerNorm(768), nn.Linear(768, 519))
        self.labels = [str(i) for i in range(519)]
        self.num_classes = 519
        self.distilled_type = "mean"

    def forward(self, waveform):
        raw = waveform.reshape(-1, 768)
        return self.head(raw), raw


def test_native_parity():
    model = FakeMAEST().eval()
    x = torch.randn(3 * 768)
    custom = CustomHead(3).eval()
    old, new = classify(model, x, custom)
    logits, features = extract(model, x)
    torch.testing.assert_close(logits, model.head[1](features))
    merge(model, custom, ["a", "b", "c"])
    scores = model(x)[0].sigmoid().mean(0)
    torch.testing.assert_close(scores[:519], old)
    torch.testing.assert_close(scores[519:], new)
    assert model.labels[-3:] == ["a", "b", "c"]
