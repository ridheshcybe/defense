"""SentinelFusion AI: encoders, fusion transformer, heads, training and evaluation.

Heavy training runs on Colab (see docs/COLAB_RUNBOOK.md); everything here also runs on CPU
for smoke tests.
"""
EMBED_DIM = 256
MODALITIES = ("HS", "MS", "RGB", "VID", "TXT")
INCIDENT_TYPES = ("none", "wildfire", "flood", "oil_spill", "algal_bloom", "industrial_plume", "landslide")
NUM_SEVERITY = 5  # 0..4
