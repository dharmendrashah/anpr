# 11. Gulf plate regions

> **Scope status (see document 00):** **Oman only for now.** The other countries are parked.

All Gulf (GCC) countries are in scope (decision D15). This document lists the plate layouts the system must handle, the pipeline steps this requires, and the rollout order.

**Source quality warning.** The layouts below come from public reference sources. Some sources disagree (noted in each section), and plate rules change over time. Every rule set must be **checked against real plate samples from the gates** before it is locked, and the footage review (document 12) is the first source of samples.

## Layouts by country

### Oman

See document 04. Three panels: up to 5 digits, 1 or 2 letters (Arabic above, Latin below), and the word for Oman in Arabic. Yellow is private, red is non-private, with special colours for government, military, police, export, inspection, and electric vehicles since May 2025.

### United Arab Emirates

Each of the seven emirates has its own graphic style and coding system. A plate shows the emirate name (Arabic and English), a code, and a number of up to 5 digits.

| Emirate | Code described by public sources | Notes |
|---|---|---|
| Dubai | A letter A to Z, and double letters such as AA, BB, CC | Up to 5 digits |
| Abu Dhabi | A numeric category code (reported as 1 to 20 and 50) | Some sources describe an "AD" prefix instead; this must be checked on samples |
| Sharjah | A numeric code 1 to 4 | Some sources describe an "SHJ" prefix instead |
| Ajman, Ras Al Khaimah, Fujairah, Umm Al Quwain | Letter codes | Formats vary by source |

The plate background and style mark the vehicle category (private, commercial, taxi and others). Plates are bilingual. Because the UAE is Oman's neighbour, UAE vehicles are the most likely foreign plates at Sohar, so the UAE is the **second country** to implement.

### Saudi Arabia

- Three letters and up to four digits. Standard plates pad the number to four digits; older or personalised plates can have fewer.
- Arabic letters and digits on the top row, Latin letters and Western digits on the bottom row. Only 17 Arabic letters are used.
- **The Latin letters are a transliteration and are not always correct,** so the Arabic reading is the primary one and the Latin reading is only a cross-check.
- Two sizes: the common square plate (about 335 by 155 mm, two rows, a strip on the right) and a single-row plate (about 520 by 110 mm).
- The strip colour and symbol give the class: white with a circle for private, yellow with an upward triangle for public transport and taxis, blue with a downward triangle for commercial, silver for temporary, green for diplomatic.

### Kuwait

- A type code followed by a number of up to 5 digits, with the words for "State of Kuwait" in Arabic.
- Type codes: 1 to 89 for private vehicles, 90 to 99 for public transport (yellow background).
- Background colour marks the category: white private, yellow public, pink commercial, blue government, black police, orange construction, and others.
- Sizes: a square plate (about 335 by 155 mm), a single-row plate (about 520 by 110 mm) and a short plate (about 335 by 85 mm).

### Qatar

- A number of up to six digits, with a stylised flag and "QATAR" in Latin and the Arabic name.
- Colour marks the category (private, taxi, trailer, dealer, diplomatic and others).
- Sources disagree on whether a letter prefix is used on some series; this must be checked on samples.
- Issued in both square and 520 by 110 mm sizes.

### Bahrain

- Horizontal layout in Arabic and Latin, issued since 2010, in a long (about 520 by 113 mm) and a square (about 305 by 153 mm) size.
- The first digit of the number gives the vehicle class (for example private use, passenger transport, goods transport, taxi).
- Coloured bands or backgrounds mark export, police, royal family and diplomatic plates.

## What this requires from the pipeline

1. **Plate-type classification:** a small classifier on the plate crop decides country, one or two rows, and colour class. It selects the rule set for the next steps.
2. **One-row and two-row plates:** the square plates used in Saudi Arabia, Kuwait, Qatar, the UAE and Bahrain have two rows. The layout step splits them and stacks them into one strip for the recogniser.
3. **Several plate shapes:** the plate detector must handle plates from long and thin to nearly square.
4. **Character set:** Latin letters, Western digits and the Arabic letters used on plates, plus Arabic digits if footage shows them.
5. **Script priority:** the primary script differs by country. For Saudi plates the Arabic letters are primary; for Oman the Latin and Arabic letters are cross-checked.
6. **Per-country validators:** each rule set defines which characters are allowed in each position, the allowed lengths and the colour that goes with each category.
7. **Unknown formats:** a plate that matches no rule set is not guessed. It is stored and sent to review, and becomes training data.
8. **Per-country accuracy:** the golden set is sliced by country so a weak country cannot hide behind a strong one (document 09).
9. **Thresholds per country:** confidence thresholds can differ per country and per gate (document 04).

## Rollout order

| Order | Country | Reason |
|---|---|---|
| 1 | Oman | The site is in Sohar; most traffic is Omani |
| 2 | UAE | Nearest neighbour; Dubai plates specifically requested; but seven emirate styles |
| 3 to 6 | Saudi Arabia, Kuwait, Qatar, Bahrain | Ordered by the share of each country found in the footage (document 12) |

The first release must at least **recognise** that a plate is from another country (and send it to review or to the backend as unrecognised) even before that country's rule set is complete.

## Data needs per country

- Real samples from the footage, labeled by humans.
- Synthetic plates for the OCR model, built from the layouts above. Fonts and plate graphics used for synthetic data must have licences that allow this.
- A slice of the golden set large enough to measure that country on its own.
