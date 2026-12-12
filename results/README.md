# results/

Metrics files copied back from Colab (`<job>_metrics.json`). Paper tables are filled
ONLY from files in this folder. Files whose name contains `smoke` come from CPU smoke
tests on synthetic data and must never be reported as results.

`latency_api.json` / `latency_api_1thread.json` (T67, `python -m api.bench`): API latency of the
production architecture with random weights (latency only, see docs/LATENCY.md).

`registry.json` (T63, `python -m ai.registry`) lists every registered checkpoint with its
version, stage (candidate / production / archived), config hash, git commit, dataset
manifest hashes, checkpoint sha256 and headline metrics. Synthetic runs are refused unless
explicitly allowed and can never be promoted. The API (T65) serves the production version
and refuses a checkpoint whose bytes no longer match its registered hash.
