# 26. Models, training and releases: one language, one page per model (plan, revision 2)

Status: 12 Dec 2026. Plan only, nothing built. Revision 2 answers seven reviews (design, code facts, readiness, plain language, zoom-out, structure, writing; scores 5 to 7 of 10). Section 12 lists what changed.

It follows the owner's message of 12 Dec about the Overview, Training and Releases pages.

## 1. Words used in this plan and on the pages

These are the only words the pages use. Each has one meaning.

| Word | Meaning |
|---|---|
| Golden set | A fixed set of checked pictures with known answers. Every model is scored on it, so scores can be compared. |
| Score | How well a model does on the golden set. Finders: from 0 to 1. Readers: the share of golden plates read exactly right. |
| Candidate | A new model that nobody has chosen yet. |
| Chosen | The best model the hub has for its job. Chosen is not on any gate. The button that makes a candidate chosen is **Promote**. |
| On the gates | In a released bundle, so the gates run it. This is the only meaning of "in use". |
| Replaced | A model that was chosen once and then beaten. It is kept. |
| Release | A numbered bundle of models. A person creates and releases it. Only then does a gate change. |
| Promotion rule | The check that says whether a candidate beats the chosen model. The word "gate" always means a physical gate. |
| Front exam | A second, stricter test for the vehicle front finder. It checks that the finder does not "find" fronts that are not there. |

A model moves through three steps, and every page shows the same strip: Candidate, Chosen, On the gates.

## 2. What is wrong today (read from the code and the live hub)

| What the owner sees | Why |
|---|---|
| Overview lists 4 models, Releases lists 3. | A release holds the 3 models a gate can run. The fourth, the digit and letter reader, is trained here but no gate runs it. The page does not say so. |
| Training has no plate digit reader. | The hub trains the two finders and the digit and letter reader. The digit reader was trained on a laptop and put into the registry by hand. |
| Many names for one model. | Overview, Releases and Training each have their own. The code names are different again. Words such as "champion", "candidate", "in use" and "promote" are mixed in the same way. |
| Jobs and Models are two tables. | A training run and the model it made are one event. |
| Ids such as `plate-6d51d47e50`. | A hash says nothing about order. |
| Better models never reach a gate on their own. | A run saves a verdict (finders only). Nothing shows it or acts on it. |

Live data, read on 12 Dec and not re-checked since:
- Plate finder: `plate-6d51d47e50` is chosen (promoted 11 Dec, score 0.575). Release 1.2.0, the one on the gates, holds `plate-3fe877059f`, which is now replaced. So the first thing the new Releases page would show is "chosen, not on the gates".
- Vehicle front finder: two candidates (0.928, 0.920) score at or above the chosen one (0.918) on the same golden set. The promotion rule refuses both: "do not cover the same classes", because they also learn rear and side. The front exam is the intended way through. A person runs it from a command line today.
- Digit and letter reader: six candidates, all at 0%. None chosen.
- Digit reader: `plate_digits-d5b45bfa1f` is chosen (80% of digits exact).
- Five old candidates have no golden-set score and can never be compared.

## 3. Four models, one name each

Names come from the owner's own dashboard, made different enough to tell apart.

| Name | Code name | Does | Trained here | In a release | Score shown as |
|---|---|---|---|---|---|
| Vehicle front finder | `truck_front` | Finds the front of the vehicle. | Yes | Yes | Finder score |
| Plate finder | `plate` | Finds the plate on the front. | Yes | Yes | Finder score |
| Digit reader | `plate_digits` | Reads the digits. The gates run it. | No, not yet | Yes | Digits read exactly, % |
| Digit and letter reader | `plate_ocr` | Reads digits and letters. A trial. | Yes | No | Whole plates read exactly, % |

The first three are the pipeline a vehicle goes through. The fourth sits under its own heading, "Trial", on every page. The two readers are never compared with each other, because "digits right" and "whole plate right" are different measures.

### One definition, in Python
Today the facts above sit in six lists: `TASKS`, `BUNDLE_TASKS`, `AUTO_TRAIN_TASKS`, `READER_TASKS`, `PILOT_TASK` and loops in `_stats`. The web app has two more. Putting names in one web file would add a ninth copy.

So: one `ModelType` list in `anpr_core` (`model_types.py`). Each entry has code name, label, order, finder or reader, the job kind that trains it, `in_bundle`, the score measures with their labels, and the promotion policy (section 7). Registry, handlers, releases, stats and the web read it. The hub serves it. The web has no list of models of its own.

## 4. Version numbers people can say

Models: a number inside the type by the order they were made. "Plate finder v6", with the hash small and grey. Worked out when the hub lists models (order by `created_at`, ties by id). Models are not deleted, so a number does not change. Models put in by hand count, because they are real models.

Releases keep `MAJOR.MINOR.PATCH`:
- New models in the bundle: minor step, 1.2.0 to 1.3.0.
- Same models with a changed note: patch step.
- A new model type in the bundle (the digit and letter reader, say): major step, 2.0.0. This needs gate software that can run it first.

The next number is the newest of every release, drafts and withdrawn ones included (the hub already refuses less, `releases_api.py:112`). The web helper `suggestVersion` does the same. The plan adds no second copy.

The note of a proposed draft is built from real versions: "Plate finder v3 to v6: score 0.554 to 0.575 on the golden set (201 pictures)." The golden set is named by its size, not a date, because only a hash is stored.

## 5. Contracts

Every new response model goes into `CONTRACT` in `tools/export_schema.py`, and types are regenerated, in the step that adds it.

- `ModelRecord` gets `promoted_at: str | None` and `promoted_by: "run" | "person" | None`, both empty for old models (shown as "date unknown"). Set inside the promote function with an injected clock.
- Hub `model_catalogue.py`: one pure function over models, jobs, releases and the `ModelType` list. One pass, one result. It serves Overview, Training, the model page and Releases, so no page asks for the same thing differently. Its pieces:
  - `ModelTypeSummary`: type, chosen model, newest candidate, release on the gates, flags (newer waiting, chosen but not released).
  - `ModelVersionView`: the model fields, `version`, `released_in`, the run that made it (or none), and a verdict worked out live.
  - A run with no model (running, failed) is its own row. A model with no run (put in by hand) shows "added by hand". All jobs are read, not the newest 50.
- Verdict: a core function `verdict.py` takes two models and returns `Verdict(passes, headline, reasons)` in plain words with the numbers and sample sizes. It wraps `gate.decide` and `ocr.decide_ocr`. The web only shows it. One route, `GET /api/models/compare?a=&b=`, serves it for any two models of one type. The job's saved `gate` stays as a record of the run and is not read for display.
- Stats: Overview moves to the catalogue. `Stats.champions` is removed when nothing reads it.

## 6. Pages

### Overview
Four tiles in section 3's order, the fourth under "Trial". Each shows name, version, score in its unit, the three-step strip, and a link to the model page. One call-out at the top when something needs a person: "Plate finder v6 is chosen. Release 1.2.0 still has v5. Create draft 1.3.0." The Releases menu item shows a count when there is one. The hard-coded step "Train again, then promote..." is replaced by this live text.

### Training (`/training`)
One table, four rows: model, chosen (version, score), newest run (version, score, verdict or progress), on the gates (release number or "chosen, not released"), action **Train**. Digit reader: "Trained outside the hub for now", no button. Runs in progress show above the table as today. The "Kind" menu goes. The three data jobs (tidy, pre-mark, get new pictures) keep their forms in a "Data jobs" section below. The pool warning, the time estimate, the usual epochs (50 for finders, 120 for the reader) and the spot-machine note move to the model page Train form.

### Model page (`/training/<code name>`)
Order of the page follows the owner's question: is it better, and can I use it?
1. Header: name, what it does, who runs it ("Release 1.2.0 on 3 of 3 gates").
2. Verdict line and the action, directly under the header. **Promote** when the rule passes. When it fails, the button is disabled and the reason is written beside it. For a replaced model: **Put back in use** (section 7).
3. Compare: the chosen model against a picked version (`?with=<id>`, default the best newer one). Lead with one number, "+0.010, needs +0.005: passes". Then a table of the measures, with a mark on any that got worse and "not comparable" where a class exists on one side only. One bar chart sits under it, on a zoomed axis, with a text readout and patterns so colour is not the only signal.
4. Versions: the one table that replaces Jobs and Models. Columns: version, started, state, score, verdict, action. Scores sit in a column grouped by golden set, current first. A running row has a progress bar and a failed row has its reason. Raw result sits in a "Details" fold.
5. Train form: epochs, "Put in use automatically if it scores better" box (section 7), the estimate and pool warning.
6. Vehicle front finder only: the front exam result and the existing pilot route. A candidate that passed the exam can ride to one gate (`releases_api.py:206`). The page links there.
7. Digit and letter reader only: a warning, "Promoting a model here stops new golden pictures being added" (the hub refuses golden changes once this reader is chosen, `api.py:577`).

Unknown or non-trainable codes in the address show a plain "no such model" page. The digit reader page has a Train button (job `train_digits`, see the end of this document).

### Releases (`/releases`)
1. The proposal (section 8) at the top, when there is one.
2. The four-model table: chosen, in the release on the gates, same or newer. The fourth row says "Not in a release. No gate runs it yet."
3. The release list and "How each release did", as now.
4. The new-release and pilot forms stay here. A pilot is fixed at creation (`pinned_to`), so it cannot live on a page of a release that does not exist yet.

### Release page (`/releases/<version>`)
A real page now, not a highlighted row. Header with version, state, dates and the gates that run it. A table of what changed compared with what is on the gates: same, or "v5 to v6, score +0.021". How the gates did on it, when released. Buttons: **Release** for a draft, **Withdraw**. A draft that holds a replaced model shows which one, disables **Release**, and offers **Rebuild draft**. The hub's refusal text changes from "promote it first" to say the model was replaced.

## 7. Rank, promote, line up

### What happens today
- Finders: a run scores the new model and the chosen model on the same golden set (re-measuring the chosen one if needed), applies the rule and saves a verdict (`train_handler`).
- Digit and letter reader: a run scores only the new reader. It does not re-measure the chosen reader and saves no verdict (`train_ocr_handler`). The rule runs only when the page asks (`check_promotion`). The earlier draft of this plan said otherwise.
- Nothing promotes by itself.

### Auto-promote: plate finder only, in the first version
The promotion policy sits in the `ModelType` list, not in an `if` in the handler.

| Model | Auto-promote | Why |
|---|---|---|
| Plate finder | Yes, when the switch is on | The golden-set rule is what decides today, and the rule suits it. |
| Vehicle front finder | No | The rule refuses a model that also learns rear and side. The front exam is the real test and it is run by hand. The page shows "Needs the front exam". |
| Digit and letter reader | No | Its run does not re-measure the chosen reader, and promoting it freezes the golden set. Both need fixing first (step 8). |
| Digit reader | None | Not trained here. |

How it works:
- A run that ends with a "better" verdict calls the same promote function the button calls, and the rule is checked a second time. A stricter bar applies to automatic promotion: twice the gain the button needs (finders +0.010) on a golden set of at least 150 pictures. Every verdict shows its sample size.
- `auto_promote` is a field of `TrainJobParams`, default false. The hub switch `ANPR_AUTO_PROMOTE` (default 0) sets it for runs the hub starts and sets the Train form box. The hub leaves the field out when false, so an older worker never sees it. Deploy the worker image before turning the switch on.
- Auto-promote never fails a job. It catches the promote errors (`KeyError`, `ValueError`, the two-champion case) and writes `promoted` and the reason in the result. A candidate that is already chosen (the same weights trained again, a spot machine rerun) is a no-op.
- Promote is safe to repeat and to interrupt. The new function writes the candidate as chosen first, then replaces the old one. After the writes it reads back: if two models are chosen, the newest `promoted_at` stays and the rest are replaced. `champion_of` stops raising on two and repairs the same way. The Promote button refuses (409) while a run of the same model is going, as starts already do. The repository has no transaction, so this is a repair rule, not a lock. Said so here.
- **Put back in use.** A replaced model can be made chosen again by a person. It exists before auto-promote does, because the chosen model is the starting point of the next training run and of pre-marking (`handlers.py:68`, `179`). A bad promotion would otherwise carry into the next run with no way back. Core function with tests.
- Chosen never reaches a gate. Gates run released bundles only (`release_for`). Auto-promote changes what the hub calls best.
- It does not touch golden or exam pictures and no threshold.
- The text "Candidates are never put into use by it" (`Training.tsx:216`), the docstring of `auto_train.py` and doc 00 are rewritten in step 8.

### Share the results
The model page is the shared result. A finished run writes one plain sentence on its row: "Plate finder v6: score 0.575, better than v5 (0.554). Chosen by the run." Messages out to people are not in this plan.

### Line up the release
No stored draft and no new route. The web works out, from the catalogue, which of the three bundle models are chosen but different from the ones in the release on the gates (`lib/releases.ts`, extending `suggestVersion`). It shows:

> Plate finder v6 is chosen. Release 1.2.0, the one on the gates, holds v5. [Create draft 1.3.0]

One click prefills the existing new-release form and the note, and creates the draft. A person opens it and presses **Release**. The existing `nextStep` text, which says "promote on the Training page", is updated. A pilot never counts as the release on the gates.

### Models scored on an older golden set
The rule refuses when two models were scored on different golden sets. A job "score again on the current golden set" fixes that. It needs a GPU run, so it is step 9.

## 8. Steps, each one passing push

Visible changes first. Auto-promote last.

1. Model types (core), `model_catalogue.py`, `ModelRecord.promoted_at` and `promoted_by`, `ModelVersionView`, `verdict.py` and `GET /api/models/compare`. Web `lib/modelTypes.ts` only formats what the hub serves. A test fails if a page renders a raw code name or the words champion, candidate, retired or "mAP". Tests: version numbers with a tie and a hand-registered model; one model per type; verdicts for each pair; plain-word strings.
2. Atomic promote and **Put back in use**, with the repair rule and the no-op on a repeat. Tests: two chosen after a crash between writes; a person and a run at once; an already-chosen candidate; a replaced model put back.
3. Training table and the four-model view, the data jobs section. Job creation checks the type: a `train` job for a model that is not a detector is refused (`api.py:719`). Update `Training.test.tsx`.
4. Model page with the compare, Versions table, Train form, the Promote button, the front finder and reader notes. Update the tests that rely on the old form.
5. Releases: four-row table, the proposal, the release page, stale draft handling, the new refusal text. Update `Releases.test.tsx`.
6. Overview tiles, the call-out and the Releases menu count. Update `Overview.test.tsx`.
7. Language pass: a table of every string (below), the one-language test, the old words removed (`glossary.ts`, `Overview.tsx`, `Releases.tsx:175`).
8. Auto-promote for the plate finder, switch off by default. `auto_promote` on `TrainJobParams`, the stricter bar, the policy field, no-op and error cases, rewritten text. Switch turned on after the owner has seen one run's verdict on the model page.
9. Later: re-measure on the current golden set (also fixes the digit and letter reader and lifts the golden freeze); a history line chart; saved training curves; training the digit reader here; a fourth model in the bundle with its gate software and release 2.0.0.

Each step also adds a `.docs/lessons-learned.md` entry for anything that broke, and the status file.

## 9. Words on the page

One label per state. Pages copy these exactly. A test reads them from `modelTypes.ts` and the hub text.

| State | Label |
|---|---|
| Candidate with a better verdict | "Scores higher. Not chosen." |
| Candidate, not better | "Not better: <reason>." |
| Candidate, no golden-set score | "No golden-set score. Cannot be compared." |
| Chosen, not in a release | "Chosen. Release 1.2.0 still has v5." |
| In a released bundle | "On the gates in release 1.2.0." |
| Replaced | "Replaced by v6." |
| The trial model | "Trial. No gate runs it yet." |
| Not trained here | "Trained outside the hub for now." |
| Running | "Training. About 12 min left." |
| Plate finder promoted by a run | "Chosen by the run on 12 Dec 02:14." |
| Front finder, blocked | "Not chosen automatically: the front exam must pass first." |
| Verdict, finders | "Better by 0.021. No class got worse." |
| Verdict, readers | "Not better. 80.0% against 80.0%. The rule needs 1.0 point more." |
| Buttons | Train, Promote, Put back in use, Create draft, Release, Withdraw, Rebuild draft |

## 10. Decisions, each with the default

| # | Question | Default |
|---|---|---|
| D1 | The fourth model on Releases. | Shown, under "Trial", marked as not in a release. The bundle stays at 3. |
| D2 | Model numbers. | v1, v2, v3 within each type. |
| D3 | Should a better vehicle front finder be chosen without the front exam? Two new ones score higher than the one now chosen, but the rule refuses them because they also learn rear and side. | No. A wrong front finder means vehicles missed or misread at every gate. A person runs the front exam by hand first. Saying Yes means faster updates and a risk of false fronts. |
| D4 | Automatic promotion. | Plate finder only. Stricter bar than the button. Off until you have seen one run's verdict. |
| D5 | Draft release. | The page shows a ready-made proposal and you click Create draft. It is not saved on its own, because a saved draft goes bad when a later promotion replaces one of its models. |
| D6 | Releasing. | Always a person. |
| D7 | Sharing results. | The model page and one sentence per run. No outgoing messages. |
| D8 | The stricter automatic bar. | Twice the button's gain, golden set of at least 150 pictures. |

## 11. What this plan cannot promise

- A chart shows what is stored. A model with no golden-set score has nothing to chart, and the page says so.
- Models scored on different golden sets are listed apart, not ranked together, until step 9.
- The promote repair rule narrows the race between two promotions. It does not remove it.
- The digit reader is trained here with `train_digits` (see "Training the digit reader here"). The real GPU run is not verified.
- Nothing is checked against a real gate. A gate changes only when a person releases.
- Wording is a first draft. It is revised after the owner reads the pages.

## 12. What changed from revision 1

| Review finding | Change |
|---|---|
| "In use" was false for a model no gate runs (design, comprehension). | Section 1 and the three-step strip. "In use" means on the gates only. |
| The reader has no verdict (structure, code facts, readiness, zoom-out). | Section 7 says so. The reader is out of auto-promote and the fix is step 9. |
| Promote can leave two or no models chosen (readiness, structure). | Repair rule, order of writes, no-op, tests (step 2). |
| No way back from a bad promotion (zoom-out, structure). | **Put back in use** before auto-promote. |
| Facts in six lists (structure). | One `ModelType` list in Python. |
| No data for "in use since" or the golden-set date (structure, readiness). | `promoted_at`; golden set named by size. |
| Merged table had no join (structure, readiness, code facts). | `ModelVersionView` built on the hub. |
| A new proposal route copied web logic (zoom-out, structure). | No route. The web extends `suggestVersion`. |
| Margins at noise level (zoom-out). | Stricter automatic bar. |
| Auto-promote first, nothing visible (zoom-out). | Visible steps first, auto-promote last, off by default. |
| Digit reader mislabelled as whole plates (design, code facts, zoom-out). | Own measure and label for each reader. |
| Compare chart hid small gaps (design). | One decision number, a table, zoomed axis. |
| Front finder page was a dead end (design, zoom-out, code facts). | Exam result and pilot link on its page. |
| Code names and jargon in the text (comprehension). | Glossary, plain strings, a table of every label. |
| Pilot form could not move (code facts, zoom-out). | It stays on `/releases`. |
| Old tests, `CONTRACT`, rollout order not named (readiness). | Named in steps 1 to 8. |

## Training the digit reader here (built after step 8)

The recipe is `experiments/ocr_finetune`, moved into the hub as job `train_digits`. It starts from the chosen digit reader and never starts from scratch (the from-scratch reader read 0 of 37 golden plates).

- **Data.** The typed plates with 3 to 5 digits (digits only), plus extra plates: backend-confirmed digits, and device reads (from the file name) that the chosen reader reads the same way at 0.9 confidence or more. Half of each batch is extra plates (`weak_share`, 0 turns it off). Golden plates, exam plates and any plate sharing golden digits are kept out by the same export the other reader uses.
- **Training.** Blur practice rises over the first 30% of steps. The last weights are kept; nothing is picked by looking at a score. One epoch is one pass over the typed plates.
- **Score.** Digits exactly right on the golden plates that have 3 to 5 digits. The chosen reader is measured again on the same plates when it was scored on another set, and its record is updated, so the comparison is fair. The new reader is saved as a candidate whose parent is the chosen one.
- **Never promotes by itself.** `auto_promote` is off for this type. A person presses Promote; the gate is the same as for the other readers.
- **Code.** `digit_net.py` moved from `apps/edge` to `apps/ml/src/anpr_ml` (only the docstring changed) so the training machine and the gates load the same code. The edge service imports it from there. The worker needs no new package: the Deep Learning VM already has PyTorch.
- **Not verified.** The trainer (`torch_digits.py`) was not run on a GPU or in CI (CI has no PyTorch); CI runs the job through a fake reader. The first real run must be read by a person: compare its score with the laptop result (80% digits, 70% on plates not seen in training). The edge image built from this commit has the moved import, so before the next edge tag the Jetson load and the reader parity test from doc 22 still have to be done.

## Decision: the digit and letter reader stays a trial (12 Dec)

Six runs read 0% of whole plates on the 150 golden plates (digits 12%, letters 8% at best). Training it from scratch on about 360 typed plates does not work (doc 16). The owner decided to leave it as a trial and rely on the Digit reader, which the gates run. It stays in the Training list and can still be trained, but nothing is built for it and it is not in a release. It would be worth reopening only if letters must be read: start it from the Digit reader's network, not from scratch.
