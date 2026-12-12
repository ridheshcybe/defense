"""T58/T59 CPU smoke tests for the per-modality encoders."""
import pytest

torch = pytest.importorskip("torch")

from torch.utils.data import DataLoader  # noqa: E402

from ai import encoders as E  # noqa: E402
from ai.data import TileDataset  # noqa: E402
from pipeline import preprocess as pp  # noqa: E402

pytestmark = pytest.mark.torch


def small_hs(**kw):
    base = dict(dim=32, spectral_channels=4, spectral_bins=8, patch=8, depth=1, heads=4, dropout=0.0)
    base.update(kw)
    return E.SpectralSpatialEncoder(**base)


@pytest.mark.parametrize("bands", [11, 13, 200])
def test_hs_encoder_any_band_count(bands):
    enc = small_hs()
    emb, tok, hw = enc.features(torch.randn(2, bands, 32, 32))
    assert emb.shape == (2, 32) and tok.shape == (2, 16, 32) and hw == (4, 4)


def test_hs_encoder_other_tile_sizes_and_bad_size():
    enc = small_hs()
    assert enc(torch.randn(1, 13, 64, 16)).shape == (1, 32)
    with pytest.raises(ValueError):
        enc(torch.randn(1, 13, 30, 32))


def test_default_encoder_has_spec_dim():
    enc = E.SpectralSpatialEncoder()
    assert enc(torch.randn(1, 13, 16, 16)).shape == (1, 256)


def test_mask_bands_and_recon_target():
    x = torch.randn(3, 10, 4, 4)
    g = torch.Generator().manual_seed(0)
    xm, m = E.mask_bands(x, 0.3, g)
    assert m.sum(1).tolist() == [3, 3, 3]
    assert (xm[m] == 0).all() and torch.equal(xm[~m], x[~m])
    t = E.recon_target(x, 5)
    assert t.shape == (3, 5, 4, 4)
    torch.testing.assert_close(t[:, 0], x[:, :2].mean(1))


def test_pretrain_model_shapes_and_ignore_label():
    model = E.EncoderPretrainModel(num_classes=3, encoder=small_hs(), recon_bins=8)
    x = torch.randn(2, 13, 32, 32)
    out = model(x)
    assert out["seg"].shape == (2, 3, 32, 32) and out["recon"].shape == (2, 8, 32, 32)
    y = torch.full((2, 32, 32), -1)
    loss, parts = E.pretrain_loss(out, x, y, 8)
    assert "seg" not in parts and torch.isfinite(loss)        # all-ignore -> recon only


def test_pretrain_smoke_on_preprocessed_tiles(tmp_path):
    """End to end on CPU: synthetic cube -> preprocess -> TileDataset -> loss goes down."""
    torch.manual_seed(0)
    cfg = pp.load_config(pp.Path("configs/preprocess/smoke.yaml"))
    pp.run(cfg, None, tmp_path)
    ds = TileDataset(tmp_path / cfg.dataset, split="train", augment=True)
    assert len(ds) > 0 and ds.num_classes() == 3
    dl = DataLoader(ds, batch_size=8, shuffle=True)
    model = E.EncoderPretrainModel(ds.num_classes(), small_hs(patch=4), recon_bins=8)
    opt = torch.optim.AdamW(model.parameters(), lr=3e-3)
    losses = []
    for _ in range(6):
        for b in dl:
            xm, _ = E.mask_bands(b["x"], 0.25)
            out = model(xm)
            loss, _ = E.pretrain_loss(out, b["x"], b["y"], 8)
            opt.zero_grad()
            loss.backward()
            opt.step()
            losses.append(loss.item())
    first, last = sum(losses[:3]) / 3, sum(losses[-3:]) / 3
    assert last < 0.7 * first, (first, last)


def test_rgb_and_video_encoders():
    rgb = E.RGBEncoder(dim=32, width=8)
    assert rgb(torch.randn(2, 3, 64, 64)).shape == (2, 32)
    vid = E.VideoEncoder(dim=32, width=8)
    x = torch.randn(2, 4, 3, 32, 32)
    mask = torch.tensor([[1, 1, 1, 1], [1, 1, 0, 0]], dtype=torch.bool)
    out = vid(x, mask)
    assert out.shape == (2, 32)
    vid.eval()
    x2 = x.clone()
    x2[1, 2:] = 99.0                                          # padded frames must not matter
    torch.testing.assert_close(vid(x, mask)[1], vid(x2, mask)[1])


def test_default_rgb_is_resnet18_scale():
    assert 10e6 < E.count_params(E.RGBEncoder()) < 13e6


def test_text_encoder_offline_and_deterministic():
    emb = E.HashingTextEmbedder(64)
    a = emb(["wildfire smoke near the ridge", "wildfire smoke near the ridge", "river flooding downtown"])
    torch.testing.assert_close(a[0], a[1])
    assert torch.allclose(a.norm(dim=1), torch.ones(3))
    assert (a[0] @ a[0]) > (a[0] @ a[2])
    enc = E.TextEncoder(dim=32, embedder=emb)
    out = enc(["oil sheen on the water"])
    assert out.shape == (1, 32)
    out.sum().backward()
    assert enc.proj[0].weight.grad is not None


def test_sinusoidal():
    s = E.sinusoidal(torch.tensor([0.0, 1.5]), 8)
    assert s.shape == (2, 8) and torch.allclose(s[0, 4:], torch.ones(4))
