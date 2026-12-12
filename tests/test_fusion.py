"""T60 tests: fusion transformer with temporal decay."""
import pytest

torch = pytest.importorskip("torch")

from ai.fusion import FusionTransformer, modality_weights  # noqa: E402

pytestmark = pytest.mark.torch


def model(**kw):
    base = dict(dim=32, depth=2, heads=4, dropout=0.0)
    base.update(kw)
    return FusionTransformer(**base).eval()


def batch(B=2, N=5, seed=0):
    g = torch.Generator().manual_seed(seed)
    return (torch.randn(B, N, 32, generator=g), torch.randint(0, 5, (B, N), generator=g),
            torch.rand(B, N, generator=g) * 10, torch.ones(B, N, dtype=torch.bool))


def test_shapes_and_attention_normalised():
    emb, mod, age, mask = batch()
    out = model()(emb, mod, age, mask)
    assert out["cls"].shape == (2, 32) and out["attn"].shape == (2, 5)
    assert (out["lambdas"] >= 0).all()
    assert (out["attn"].sum(1) <= 1.0 + 1e-5).all()


def test_padding_is_ignored():
    m = model()
    emb, mod, age, mask = batch(B=1, N=4)
    mask[0, 3] = False
    a = m(emb, mod, age, mask)["cls"]
    emb2 = emb.clone()
    emb2[0, 3] = 1000.0
    age2 = age.clone()
    age2[0, 3] = 999.0
    torch.testing.assert_close(a, m(emb2, mod, age2, mask)["cls"])
    assert m(emb, mod, age, mask)["attn"][0, 3] == 0


def test_bias_formula_and_cls_key_zero():
    m = model(init_lambda=0.5)
    mod = torch.tensor([[5, 0, 1]])                         # CLS + HS + MS
    t = torch.tensor([[0.0, 2.0, 6.0]])
    b = m.decay_bias(mod, t)[0]
    lam = m.lambdas()
    torch.testing.assert_close(b[0, 1], -lam[0] * 2)
    torch.testing.assert_close(b[1, 2], -lam[1] * 4)
    assert b[2, 0] == 0                                    # attending to CLS is never decayed
    assert torch.equal(model(decay=False).decay_bias(mod, t), torch.zeros(1, 3, 3))


def test_stale_observation_gets_less_attention():
    """Same content, one fresh and one stale: with decay the fresh one gets more weight."""
    m = model(depth=1, init_lambda=1.0)
    e = torch.randn(1, 1, 32).repeat(1, 2, 1)
    mod = torch.tensor([[1, 1]])
    out = m(e, mod, torch.tensor([[0.5, 30.0]]))
    assert out["attn"][0, 0] > 5 * out["attn"][0, 1]
    flat = model(depth=1, decay=False)
    flat.load_state_dict(m.state_dict())
    o2 = flat(e, mod, torch.tensor([[0.5, 30.0]]))
    assert abs(float(o2["attn"][0, 0] / o2["attn"][0, 1]) - 1) < 0.5


def test_lambda_learns_and_stays_non_negative():
    torch.manual_seed(0)
    m = FusionTransformer(dim=16, depth=1, heads=2, dropout=0.0)
    head = torch.nn.Linear(16, 1)
    opt = torch.optim.Adam(list(m.parameters()) + list(head.parameters()), lr=0.05)
    for _ in range(40):
        # target = value of the freshest observation -> model should learn to decay
        emb = torch.randn(16, 3, 16)
        age = torch.stack([torch.zeros(16), torch.full((16,), 20.0), torch.full((16,), 40.0)], 1)
        y = emb[:, 0, :1]
        loss = torch.nn.functional.mse_loss(head(m(emb, torch.ones(16, 3, dtype=torch.long), age)["cls"]), y)
        opt.zero_grad()
        loss.backward()
        opt.step()
    assert (m.lambdas() >= 0).all() and m.raw_lambda.grad is not None


def test_modality_weights():
    attn = torch.tensor([[0.2, 0.2, 0.4, 0.0]])
    mod = torch.tensor([[0, 0, 4, 1]])
    mask = torch.tensor([[True, True, True, False]])
    (w,) = modality_weights(attn, mod, mask)
    assert w == pytest.approx({"HS": 0.5, "TXT": 0.5})
