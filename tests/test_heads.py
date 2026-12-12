"""T61 tests: heads, heteroscedastic loss, MC dropout uncertainty, temperature scaling."""
import pytest

torch = pytest.importorskip("torch")

from ai import heads as H  # noqa: E402

pytestmark = pytest.mark.torch


def test_head_shapes_and_monotone_severity():
    h = H.IncidentHeads(dim=16)
    out = h(torch.randn(4, 16))
    assert out["type_logits"].shape == (4, 7) and out["sev_logits"].shape == (4, 4)
    p_gt = torch.sigmoid(out["sev_logits"])
    assert (p_gt[:, :-1] >= p_gt[:, 1:] - 1e-6).all()          # P(sev>k) non-increasing
    s = H.severity_from_logits(out["sev_logits"])
    assert ((s >= 0) & (s <= 4)).all()


def test_coral_targets():
    t = H.coral_targets(torch.tensor([0, 2, 4]), 4)
    assert t.tolist() == [[0, 0, 0, 0], [1, 1, 0, 0], [1, 1, 1, 1]]


def test_heteroscedastic_nll_matches_ce_at_zero_variance():
    logits = torch.randn(5, 7)
    y = torch.randint(0, 7, (5,))
    nll = H.heteroscedastic_nll(logits, torch.full((5,), -10.0), y)
    torch.testing.assert_close(nll, torch.nn.functional.cross_entropy(logits, y), atol=1e-2, rtol=0)


def test_heads_train_on_separable_toy_problem():
    torch.manual_seed(0)
    z = torch.randn(256, 16)
    y = (z[:, 0] > 0).long() + 2 * (z[:, 1] > 0).long()        # 4 classes
    sev = (z[:, 2] > 0).long() * 3
    sev[:10] = -1                                               # unknown severity ignored
    h = H.IncidentHeads(dim=16, dropout=0.0)
    opt = torch.optim.Adam(h.parameters(), lr=1e-2)
    for _ in range(200):
        loss, parts = H.heads_loss(h(z), y, sev, samples=4)
        opt.zero_grad()
        loss.backward()
        opt.step()
    h.eval()
    acc = (h(z)["type_logits"].argmax(-1) == y).float().mean()
    assert acc > 0.9 and "severity" in parts


def test_mc_dropout_uncertainty_decomposition():
    torch.manual_seed(0)
    h = H.IncidentHeads(dim=16, dropout=0.5)
    z = torch.randn(8, 16)
    pred = H.mc_predict(lambda: h(z), passes=20, model=h)
    assert pred.probs.shape == (8, 7)
    torch.testing.assert_close(pred.probs.sum(-1), torch.ones(8))
    for u in (pred.epistemic, pred.aleatoric, pred.total):
        assert ((u >= 0) & (u <= 1 + 1e-6)).all()
    torch.testing.assert_close(pred.total, pred.aleatoric + pred.epistemic, atol=1e-5, rtol=0)
    assert pred.epistemic.mean() > 0                         # dropout active -> disagreement
    h.eval()
    det = H.mc_predict(lambda: h(z), passes=5)               # no dropout -> no epistemic
    assert det.epistemic.max() < 1e-5
    assert not h.training


def test_temperature_scaling_reduces_ece_on_overconfident_logits():
    torch.manual_seed(0)
    n, c = 2000, 7
    labels = torch.randint(0, c, (n,))
    logits = torch.randn(n, c)
    logits[torch.arange(n), labels] += 1.5                   # informative...
    logits *= 4.0                                            # ...but overconfident
    t = H.fit_temperature(logits, labels)
    assert t > 1.5
    before = H.ece(torch.softmax(logits, -1), labels)
    after = H.ece(torch.softmax(logits / t, -1), labels)
    assert after < before / 2


def test_ece_perfect_and_bad():
    labels = torch.tensor([0, 1, 0, 1])
    assert H.ece(torch.eye(2)[labels], labels) == pytest.approx(0.0)
    assert H.ece(torch.eye(2)[1 - labels], labels) == pytest.approx(1.0)
