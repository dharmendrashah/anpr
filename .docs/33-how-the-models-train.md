# How a new model is trained, scored and chosen (13 Dec)

Three models are trained by the hub: the vehicle front finder, the plate finder and the digit reader.
Every run starts from the chosen model's weights and learns from the data below. A run never puts a
model on a gate by itself. A person makes a release and installs it, one gate first.

## The whole loop

```mermaid
flowchart TD
    G[Gate sees a truck<br/>front, plate, digits, picture] -->|edge 1.10.0: every read is asked| B[Backend<br/>weighbridge list]
    B -->|found: digits match| OK[Confirmed capture<br/>needs nobody]
    B -->|not found, rejected, error| R[A person checks it<br/>front box, plate box, typed plate]
    G -->|no plate or doubtful| R
    OK --> D[(Training pool)]
    R --> D

    D --> T{Start a run}
    T -->|100 checked pictures waiting<br/>and 24 h since the last run| A[Automatic start]
    T -->|a person asks| M[Manual start]
    A --> S
    M --> S

    S[Split the pool] --> TR[Train, about 85% of the rest<br/>learns from these]
    S --> VA[Validation, about 15% of the rest<br/>picks the best epoch<br/>split by vehicle]
    S --> GO[Golden set<br/>never trained on<br/>the main exam]
    S --> LV[Live set, digit reader<br/>newest 20% of passed captures<br/>never trained on]

    TR --> FT[Fine-tune from the chosen model<br/>spot GPU, deletes itself]
    VA --> FT
    FT --> NEW[New candidate model]

    NEW --> SC1[Score on golden]
    GO --> SC1
    NEW --> SC2[Score on live set]
    LV --> SC2
    NEW --> SC3[Front finder only:<br/>front exam]

    SC1 --> GATE{Gate}
    SC2 --> GATE
    SC3 --> GATE
    GATE -->|any rule fails| KEEP[Stays a candidate<br/>reason shown, Promote greyed]
    GATE -->|all pass| CH[Can be chosen<br/>plate finder: may choose itself<br/>others: a person presses Promote]

    CH --> REL[Draft a release<br/>front + plate + digits]
    REL --> PERSON[A person releases<br/>one gate first]
    PERSON --> G
```

## What each model learns from

| Model | Training pictures | Box or text comes from | Left out of training |
|---|---|---|---|
| Vehicle front finder | checked pictures, rear and side views as "not a front", confirmed captures | people's boxes; for confirmed captures the backend front box | golden pictures, exam pictures, unchecked pictures |
| Plate finder | checked pictures, confirmed captures | people's boxes; for confirmed captures the backend plate box | golden pictures, exam pictures, unchecked pictures |
| Digit reader | plates people typed; confirmed passes nobody typed (at most 8 per plate); gate reads it is sure of (half of every batch) | typed text; backend digits; the gate's own read | golden pictures, exam pictures, unreadable plates, the live set |

Hold-out relaxed on 13 Dec: a picture of a golden truck (same plate digits, same gate within 10
minutes) can now train. Only the golden pictures themselves stay out.

## The gate: when a new model may be chosen

| Rule | Front finder | Plate finder | Digit reader |
|---|---|---|---|
| Golden score gain | at least +0.005 | at least +0.005 (+0.01 for automatic choice) | at least +0.01 |
| No single class worse by more than | 0.02 | 0.02 | digits or letters worse by no more than 0.03 |
| Front exam | must pass; not frozen yet | not used | not used |
| Live set | not used | not used | at least 30 passes, same ones for both readers, new reader not worse |
| Who presses the button | a person | the hub may, a person still releases | a person |

## What the score means

- Golden set: 283 pictures for the finders, 193 for the digit reader, half day and half night. Never trained on.
  It is partly seen now, because the hold-out was relaxed.
- Validation: split by vehicle, so a truck is never in both training and validation. Still unseen.
- Live set: the newest passed captures. Unseen, but all of them were already read correctly, so it can only catch a reader that got worse.
- Front exam: a frozen set of near fronts, false fronts and rejected passes. Strict hold-out.

## Where more data helps

- Front and plate finders: more vehicle types, more cameras and angles. Night is already 42% of their training pictures.
- Digit reader: hard plates (blurred, night, 5 digits) typed by people. Confirmed passes add mostly easy examples.
- Edge 1.10.0 sends unsure reads to the backend too. Where the backend matches a different number, that is a free corrected label.
