#!/usr/bin/env python3
"""Put the two digit readers into the hub's model list, so a release can include one.

  - the reader the gates already run (`oman-lp-ocr-digit.pt`): registered as the champion, because
    it is the model in use today
  - the fine-tuned reader: registered as a candidate, to be promoted through the gate

Both were measured on the same 150 typed golden plates (digits only), see
`experiments/ocr_finetune/` and the `metrics.json` next to the weights. Run on a laptop with
`ANPR_GCP_TOKEN=$(gcloud auth print-access-token)`. Safe to run again: the same weights are never
registered twice.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from anpr_core.models import ModelStatus
from anpr_core.ocr import DIGITS_TASK, OcrMetrics
from anpr_core.registry import register_ocr_model
from anpr_ml.wiring import CloudConfig, utc_now_iso

GOLDEN = "digits-150"  # the 150 typed golden plates, read for their digits only
PRODUCTION_DIGITS = 0.71
TUNED_DIGITS = 0.80
TUNED_SURE_PRECISION = 0.94  # of the reads it was at least 90% sure of, the share that were right


def digit_metrics(exact: float, sure_exact: float) -> OcrMetrics:
    """These readers read digits only, so `exact` is the digit block. Letters and per-character
    accuracy were not measured, and the number of sure reads was not kept: they are left at 0."""
    return OcrMetrics(
        golden_version=GOLDEN,
        images=150,
        exact=exact,
        digits_exact=exact,
        letters_exact=0.0,
        char_accuracy=0.0,
        by_blur={},
        sure_reads=0,
        sure_exact=sure_exact,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--production", type=Path, required=True, help="oman-lp-ocr-digit.pt")
    parser.add_argument("--tuned", type=Path, required=True, help="the fine-tuned best.pt")
    args = parser.parse_args(argv)
    if not os.environ.get("ANPR_GCP_TOKEN"):
        print("set ANPR_GCP_TOKEN=$(gcloud auth print-access-token) first", file=sys.stderr)
        return 2

    from anpr_gcp.clients import create_object_store, create_repositories
    from anpr_ml.wiring import _local_credentials

    config = CloudConfig()
    credentials = _local_credentials()
    store = create_object_store(config.project, credentials)
    _, models, _ = create_repositories(config.project, config.database, credentials)
    prefix = f"gs://{config.bucket}/models"
    now = utc_now_iso()

    old = register_ocr_model(
        models,
        store,
        weights=args.production.read_bytes(),
        models_prefix=prefix,
        created_at=now,
        task_name=DIGITS_TASK,
        status=ModelStatus.CHAMPION,
        ocr=digit_metrics(PRODUCTION_DIGITS, 0.97),
    )
    tuned = register_ocr_model(
        models,
        store,
        weights=args.tuned.read_bytes(),
        models_prefix=prefix,
        created_at=now,
        task_name=DIGITS_TASK,
        parent_id=old.id,
        dataset_version="finetune-2026-12-09",
        ocr=digit_metrics(TUNED_DIGITS, TUNED_SURE_PRECISION),
    )
    print(f"production reader: {old.id} ({old.status.value})")
    print(f"fine-tuned reader: {tuned.id} ({tuned.status.value})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
