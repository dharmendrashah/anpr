# Can a vision-language model read our plates? (2026-12-10)

`run.py <model> [limit]` cuts every golden typed plate the way the gate does (192 x 64, shown at 4x),
asks a Gemini model on Vertex AI (`lh-jss`, location `global`) to read it, and scores the answer
against what a person typed. `probe.py` checks that a model answers. Nothing is written to the hub.
Run it from the repo root with the service account in `.creds/gcp.json`. Results go to `/tmp/vlm_read/`.

Models that answered in this project: `gemini-3-flash-preview` and `gemini-3.1-pro-preview`.
Cost of one full run on the 150 plates: 180k to 250k tokens.

Results and what they mean: `.docs/16-reading-the-plate.md`, section "A vision model as a second reader".
