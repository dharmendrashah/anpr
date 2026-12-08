# Fine-tuning the old digit reader (2026-12-09)

The company's digit reader (`oman-lp-ocr-digit.pt`, a CNN + BiLSTM trained with CTC; its code is in
the old project under `vendor/anpr/utils/ocr/`) fine-tuned on the plates people typed, plus plates
labelled where the old reader and the device's own read agree, with synthetic motion blur added.

Run order (paths inside the scripts point at `/tmp/ft` and the old project; adjust them):
1. `export_typed.py`: cut every typed plate (192 x 64) from the hub photos.
2. `export_weak.py`: cut every other reviewed plate with its device read from the file name.
3. `finetune.py --steps 1200 --lr 3e-4 --aug 0.9`: labels the weak plates (reader >= 0.9 sure **and**
   equal to the device digits), drops any plate whose digits a golden plate has, then trains half
   typed, half weak, blur raised over the first 30% of steps. The final checkpoint is kept; nothing
   is chosen by looking at a score.
4. `cleancheck.py`: scores old and tuned readers on all golden plates and on the golden plates
   whose digits were never seen in training (the honest generalisation test).

Results and what they mean: `.docs/16-reading-the-plate.md`.
