# 04. ANPR models and pipeline

Diagrams: draw.io page 1 (ANPR pipeline) and page 2 (OCR detail).

## Pipeline in one view

Per frame, on the edge:

1. **Ingest:** decode the camera stream with hardware decode. Always work on the latest frame and drop stale ones.
2. **Detect:** one detector finds vehicles and plates in a single pass.
3. **Track:** link detections across frames so one vehicle pass has one track.
4. **Orientation gate:** decide whether the vehicle faces the camera. Rear-facing vehicles stop here.
5. **Plate association:** attach each plate to its vehicle track.
6. **Best-frame selection:** keep the sharpest, largest, most frontal plate crops for the track.
7. **Plate-type classification:** a small classifier on the plate crop decides the country, layout (one or two rows) and colour class, which selects the rule set (document 11).
8. **Preprocess and OCR:** read the plate text and a confidence for each character.
9. **Postprocess and validate:** apply the selected rule set and correct ambiguous characters by position.
10. **Vote across frames:** combine reads from several frames into one result.
11. **Score and route:** accept the read, or send the vehicle to review.

## Detector

**Detector choice and licence (decision D12):** Ultralytics YOLO is AGPL-3.0 and is **not used**, including its pretrained weights and its training and export tooling. The detector comes from a permissively licensed family. The shortlist for the benchmark spike:

| Candidate | Licence | Notes |
|---|---|---|
| YOLOX (Tiny, S) | Apache-2.0 | Anchor-free CNN, well-trodden TensorRT export |
| RTMDet (Tiny, S) | Apache-2.0 | Strong lightweight CNN from MMDetection |
| PP-YOLOE+ (S) | Apache-2.0 | PaddleDetection; designed to deploy with TensorRT on Jetson |
| D-FINE (Nano, Small), RT-DETRv2, RF-DETR (Nano, Small) | Apache-2.0 | Transformer-based, NMS-free; usually heavier on an Orin Nano, kept as challengers |

The spike measures accuracy on our footage and latency on the Orin Nano, and picks one. Pretrained weights must be checked as well as the code licence (some projects release permissive code with restricted weights, for example YOLO-NAS); this is risk R15. Third-party training code is wrapped behind typed interfaces so the rest of the repository stays strictly typed.

**Single-pass design (decision D5):** one detector with three classes: `vehicle_front`, `vehicle_rear` and `plate`. This needs one inference per frame instead of two, which matters on the Orin Nano. A plate is associated to a vehicle when its box lies inside the vehicle box.

**Fallback:** the original two-model design (a vehicle detector with an orientation classifier, then a plate detector on the vehicle crop), kept if the single-pass model reads small plates poorly at the chosen input size.

**Size and precision:** a tiny or small model exported through ONNX to TensorRT FP16. INT8 is used only if the latency budget forces it, and thresholds must then be re-chosen on the INT8 model because INT8 can shift confidence values.

## Accuracy programme

The steps that raise accuracy, in priority order, are in document 00: human-checked ground truth first, then a rebuilt letter reader (both scripts, synthetic data), voting across frames, a careful use of the backend as a check, and calibration with abstention. Plate width is **not** the cause of the weak letters (document 12).

## Starting point: the existing models and pipeline

The existing `anpr-detections` service (document 13) already implements much of this pipeline for Oman, and the new work builds on it:

| Stage | Existing | Change in the new design |
|---|---|---|
| Vehicle detection | A model that detects `truck_front`, tracked with ByteTrack | Extended to all vehicle types and to the `vehicle_rear` class, and moved to a permissive architecture |
| Plate detection | An Oman plate detector run inside vehicle crops | Retrained on more countries, plate shapes and the footage; part of the single-pass detector if the benchmark allows |
| Plate choice | A best-plate trigger per passage (size, sharpness, confidence, region, aspect ratio) | Kept, with early exit once confidence is high |
| OCR | A CTC digit reader plus a separate suffix reader (letters A, B, D, H, K, L, M, R, S, T, W, Y, one or two) | Extended to more countries and to the Arabic letters; the Arabic and Latin letters are cross-checked |
| Plate rules | An Oman normalisation policy (Arabic-Indic digits, whitespace, symbols) | Becomes the Oman rule set in the plug-in design (document 11) |

The device databases show the **digit reader is good and improving** (about 85 to 90% agreement with the backend in November and December) while the **suffix reader is weak** (document 12). The letters are therefore the first thing to improve, using the Arabic and Latin cross-check and the labeled footage. The existing models are the **baseline**. A new model is only promoted when it beats the baseline on the golden set (document 06). They are also used as a **teacher** to pre-label footage (document 12), subject to the licence note in document 13.

## Front-only rule

A plate looks the same from the front and the back, so the plate detector alone cannot enforce this. The orientation decision combines two signals:

1. **Appearance:** the `vehicle_front` and `vehicle_rear` classes (grille and headlights versus taillights and boot).
2. **Motion:** the tracker shows whether the vehicle is approaching or receding. The camera faces incoming traffic, so a receding vehicle is rear-facing. At these gates traffic is very slow, so the motion signal is slower to build but also less noisy.

When the two signals disagree, the vehicle is treated as **uncertain** and is not sent to OCR as front-facing automatically. It goes to review with both signals recorded.

A rear-facing vehicle is **dropped**: it never reaches OCR or the access decision. It is stored as a `dropped_rear` record with the reason, a crop and the scores, so a wrongly dropped front plate can be found and corrected. A small random sample of drops is audited by humans (document 06).

**Cold start:** the existing `truck_front` model already finds the front of trucks, so it gives a ready pre-label for front-facing trucks. For other vehicles, and for rear views, a zero-shot model pre-labels front versus rear on the site footage. Reviewers correct these labels in the dashboard, and the orientation classes improve with every correction. A weighbridge sees mostly trucks, so the first gates may see few cars; the data must reflect that.

## Oman plate rules

Facts below come from public sources and should be **confirmed against real samples from the gates** before the rules are locked.

### Standard layout (since 2001)

A plate has three bordered panels, read left to right:

1. **Number:** up to five digits, in Western digits.
2. **Letters:** one or two letters, shown in **Arabic on top and Latin below**.
3. **Country:** the word for Oman, in Arabic.

Size is about 520 by 110 mm for the front plate; some vehicles use smaller formats.

### Plate colour is the vehicle category

| Colour | Meaning |
|---|---|
| Yellow, black text | Private vehicle |
| Red, white text | Non-private: commercial, taxi, rental, driving school |
| White, red text | Government |
| Black, white text | Military or armed forces |
| Blue, white text | Police, and export plates |
| Green | Vehicle inspection |
| EV symbol added | Electric vehicles, since 28 May 2025 (yellow private, red commercial, black for off-road use) |

### Letters

- Private plates use a limited set of letters. Reported letters include A, B, D, H, M, R, S, W and Y. Sohar is in Al Batinah, so letter B is likely common at these gates.
- Reserved letters on red plates: K, KA, KB for taxis; KK for larger passenger vehicles; T for rental cars; TT for driving schools. A second letter K or L is reserved for vehicles over 3.5 tonnes and L is used for motorcycles.
- Letters are assigned in sequence and not coded by region for private plates, so the letter must be read, not inferred.

### What the layout gives us for free

- **Dual-script check:** the letter appears in both Arabic and Latin. The OCR reads both and the two must agree. Agreement raises confidence; disagreement lowers it and can trigger review.
- **Digit-versus-letter positions:** the number panel only holds digits and the letter panel only holds letters, so O/0, I/1, B/8 and S/5 confusions can be corrected by position.
- **Colour:** the plate background colour is a cheap, reliable extra signal for plate category.

### Other countries (all Gulf states)

All Gulf (GCC) countries are in scope. Each country is a **plug-in rule set** with its own plate layouts, character set, colours and validator; adding one means adding a rule set and training data, not changing the pipeline. The first release implements **Oman fully, then the UAE**, followed by Saudi Arabia, Kuwait, Qatar and Bahrain in an order set by the traffic mix found in the existing footage (document 12). The layouts and the extra pipeline steps this requires (a plate-type classifier and two-line handling) are in [document 11](11-gulf-plate-regions.md).

## OCR

- **Model:** a compact recogniser with a CTC head, trained on a mix of synthetic plates per region (correct fonts, layouts, colours) and human-corrected real crops, with augmentation for blur, glare, rain, dust, night, and angle.
- **Character set:** Western digits, Latin letters, and the Arabic letters used on plates in all supported countries. Reading both scripts where a plate shows both is intentional.
- **Two-line plates:** many Gulf plates are square, with Arabic on the top row and Latin on the bottom row (document 11). A layout check splits them and stacks them into one strip for the recogniser.
- **Output:** text, a confidence for each character, and the plate colour class.

## Scoring and routing

- **Score:** the minimum of the average character confidence and the agreement across frames. Using the minimum means a read is only as strong as its weakest part.
- **Accept** when the score is above the gate's threshold, the format is valid for the detected country and layout, the Arabic and Latin letters agree (where the plate shows both), and the orientation is confidently front. An accepted read is then sent to the **backend verification** step (document 05); acceptance alone never opens the barrier.
- **Review** when any of those fail. The vehicle is not opened automatically and the crop goes to the review queue.
- **Thresholds are per gate** and are recalibrated from review results, so false opens and needless reviews both fall over time.

## Very slow traffic

At these gates a vehicle is in view for a long time, so many frames of the plate are available. This helps in three ways: voting across frames is strong, the best-frame selector has plenty to choose from, and the decision can come as soon as a read is confident instead of waiting for a fixed number of frames. The 500 ms budget (document 05) is therefore easier than for fast traffic, but the stream decode delay remains the main unknown.
