# FDA benchmark

- Date: 2026-12-08
- Model: claude-sonnet-5-5
- openFDA query: `report_date:[20240101 TO 20261231] AND product_type:Drugs` (sort `report_date:desc`, records without code_info dropped)
- Records: 20
- Component tested: `parse_notice` only (real Claude call, no tuning to these results).

## Results per record

| recall_number | product | expected lots | extracted lots | verdict |
|---|---|---|---|---|
| D-0184-2027 | shield labs BODY ACNE WASH (benzoyl p... | 0728P7 | 0728P7 | correct |
| D-0193-2027 | Dasatinib Tablets, 100 mg, 30 Tablets... | 6267124 | 6267124 | correct |
| D-0183-2027 | Amiodarone Hydrochloride Tablets, USP... | ZMRH25054 | ZMRH25054 | correct |
| D-0187-2027 | Sumatriptan and Naproxen Sodium Table... | DNG0559A | DNG0559A | correct |
|  | Succinylcholine Chloride 120 mg/6mL, ... | SUCCI12020260727 | SUCCI12020260727, SUCC12020260729, SU... | correct |
| D-0186-2027 | Sumatriptan and Naproxen Sodium Table... | DNG0559B | DNG0559B | correct |
| D-0190-2027 | Cyanocobalamin Injection, USP, 1,000 ... | 25431, 25431A | 25431, 25431A | correct |
| D-0188-2027 | foamgle Mouthwash, Super Mint (Allant... | EF10A | EF10A | correct |
| D-0191-2027 | Sterile Water for Injection, USP, 200... | J5P180 | J5P180 | correct |
| D-0176-2027 | ORL Organic Oral Care Cinnamint tooth... | 241209P3, 250129P3, 250508P3, 25112P3... | 241209P3, 250129P3, 250508P3, 25112P3... | correct |
| D-0177-2027 | ORL Organic Oral Care Fresh Mint natu... | 250121P7, 250505P7, 250508P7, 250516P... | 250121P7, 250505P7, 250508P7, 250516P... | correct |
| D-0180-2027 | ORL Organic Oral Care Fresh mint mout... | 240710P6, 240711P6, 240807P6, 241118P... | 240710P6, 240711P6, 240807P6, 241118P... | correct |
| D-0178-2027 | ORL Organic Oral Care Bubblegum Kids ... | 241029P9, 250505P9, 250520P9, 260406P9 | 241029P9, 250505P9, 250520P9, 260406P9 | correct |
| D-0189-2027 | UMARY Acido Hialuronico, also known a... | - | - | no ground truth |
| D-0174-2027 | Lisdexamfetamine Dimesylate Capsules ... | AD97036, AE05842 | AD97036, AE05842 | correct |
| D-0179-2027 | Organic Oral Care Cinnamint Kids Mout... | 241101P10, 241212P10 | 241101P10, 241212P10 | correct |
| D-0175-2027 | ORL Organic Oral Care Bubblegum Kids ... | 241029P4, 250414P4, 250520P4, 260406P... | 241029P4, 250414P4, 250520P4, 260406P... | correct |
| D-0145-2027 | THYMOSIN ALPHA-1 (MDV) 3MG/ML **5ML**... | 2033588, 2044847 | 2033588, 2044847 | correct |
| D-0122-2027 | CAGRILINTIDE/GLYCINE/B12 (MDV) 3.75/5... | 2021027 | 2021027 | correct |
| D-0125-2027 | CJC-1295/IPAMORELIN (MDV) 2/2MG/ML **... | 2030999, 2060091 | 2030999, 2060091 | correct |

## Totals

| metric | count | percent |
|---|---|---|
| lots fully correct (of 19 with ground truth) | 19 | 100.0% |
| lots partial | 0 | 0.0% |
| records with a lot NOT in the source text | 0 | 0.0% |
| asked for clarification (of 20) | 12 | 60.0% |
| product found (of 20) | 20 | 100.0% |
| API/parse errors | 0 | - |

## Cost of this run

- Claude calls: 20; input tokens 4530, output tokens 9197, cache write 1826, cache read 34694.
- Estimated cost: $0.1125

## Limitations

- The ground truth is approximate: expected lots are pulled from `code_info` with regular expressions (tokens after Lot / Lot # / Lot No / Lots:). Unusual formats can be missed or over-captured, so some `missed` or `partial` rows are ground-truth problems, not parser problems.
- Records with no recognizable lot label have no ground truth and are excluded from the lot percentages.
- The data is US FDA only, so formats do not represent other regulators or languages.
- Small sample (20 records): percentages carry wide uncertainty.
- The notice text is built from the FDA fields, so it is cleaner than a real pharmacy email or fax.
- A wrong-lot check only tests that the extracted lot appears in the source text, not that it is the right lot.

## Why clarification is requested

Re-ran `parse_notice` once on the same 20 saved FDA records and read the `missing` and `rejected` lists of each result. 11 of 20 records had at least one missing required field.

| required field | reason | count |
|---|---|---|
| form | absent_in_text | 3 |
| form | not_extracted | 2 |
| form | rejected | 1 |
| lots | rejected | 1 |
| strength | absent_in_text | 6 |

Reasons: `absent_in_text` = no strength/form-like pattern in the notice text (heuristic); `not_extracted` = the text has such a pattern but the model returned null; `rejected:*` = the model returned a value and `verify_quotes` rejected it.

Reading the notice text of every missing case (not only the heuristic):

- **strength, 6 records, truly absent.** All six are ORL Oral Care toothpaste/mouthwash records. The text only gives a size (`4 oz.`, `16.9 oz.`), no concentration. Nothing to extract; asking is correct.
- **form, 3 records, absent as a word.** The three Victory Medical Center peptide records (e.g. `THYMOSIN ALPHA-1 (MDV) 3MG/ML **5ML**`) only say `MDV` (an abbreviation for multi-dose vial), never a spelled-out dosage form.
- **form, 2 records, present but model returned null.** `Bubblegum Kids Mouthwash` and `Bubblegum Kids natural toothpaste` contain the word, yet the model returned null for `form` in this pass. In the stability runs the same inputs returned a form in only 1 of 5 and 2 of 5 runs, so this is model variability, not a missing field.
- **form, 1 record, present but rejected by `verify_quotes`.** The Succinylcholine notice says `Injection for IV use`; the model's value was rejected with `value_not_in_quote` (the value was not inside the quote it gave). A real extraction was thrown away by the safety check.
- **lots, 1 record, truly absent.** `All lots within expiry` is not a lot number, so it is rejected as `not_a_lot_number` and the agent asks. Correct behaviour.

Evidence-based conclusion: 8 of the 11 records that asked for clarification asked only for fields that really are not in the text (strength for oral-care products, form for `MDV` peptides, lots for `All lots within expiry`). 3 records (D-0178, D-0175, no-number Succinylcholine) had at least one field lost to model variability or to `verify_quotes`; of these only the Succinylcholine record would have been clean otherwise, because the other two also lack strength. So at most 1 of 20 records (5%) asked unnecessarily because of the parser, while 8 of 20 (40%) ask only because the required-field policy (product, lots, strength, form) does not fit oral-care products and compounded peptides (2 more records ask for strength for the same reason on top of a model miss). Whether strength/form should stay required for such products is a design decision, not a parsing bug.

The earlier run reported 12 of 20 (60%) asking for clarification; this pass gives 11 of 20 (55%). The difference is run-to-run variation (see Stability), not a code change.

## Stability (5 runs)

Same saved inputs, 5 independent `parse_notice` calls each (12 inputs, 50 calls in the stability set).

| input | lots | product | strength | form | needs_clarification |
|---|---|---|---|---|---|
| 0:D-0184-2027 | same | same | same | DIFFERENT | DIFFERENT |
| 2:D-0183-2027 | same | same | same | same | same |
| 4:(no number) | same | same | same | same | same |
| 6:D-0190-2027 | same | same | same | same | same |
| 8:D-0191-2027 | same | same | DIFFERENT | same | DIFFERENT |
| 10:D-0177-2027 | same | same | same | same | same |
| 12:D-0178-2027 | same | DIFFERENT | same | DIFFERENT | same |
| 14:D-0174-2027 | same | same | same | same | same |
| 16:D-0175-2027 | same | same | same | DIFFERENT | same |
| 18:D-0122-2027 | same | same | same | same | same |
| case1_clear.txt | same | same | same | same | same |
| case7_arabic_full.txt | same | DIFFERENT | same | same | same |

- Cells identical across runs: 86.7% (inputs x 5 fields); inputs identical in every field: 7 of 12.
- Per field (inputs identical / total): lots 12/12, product 10/12, strength 11/12, form 9/12, needs_clarification 10/12.

- Lots were identical in all 12 inputs and in all 5 runs, including both of our own notices (`B-204`; the Arabic notice `B-٢٠٤` normalizes to `B204`). No run produced a lot that is not in the source text.
- Instability is in the optional-looking fields: `form` (3 inputs differ), `product` (2), `needs_clarification` (2), `strength` (1). Examples: D-0184 returned `wash` as the form in 1 run and null in 4; D-0191 returned strength `2000 mL` in 4 of 5 runs and null in 1, which flipped the run to needs_clarification; for D-0178 the product string sometimes included `, 16.9 oz.`.
- Arabic notice (`case7_arabic_full.txt`, 5 runs): lots, strength (`٥٠٠ ملغ`), form (`كبسولات`) and needs_clarification (False) were identical every time. Only the product string differed: `أموكسيسيلين ٥٠٠ ملغ كبسولات` in 2 runs and `أموكسيسيلين` in 3. The English `case1_clear.txt` was identical in every field.
- Run 1 of the 10 FDA inputs is the same call used for the clarification table above; the other 4 runs per input and all 5 runs of our own notices were new calls (50 new calls in the stability set, 70 calls in the whole analysis).
- The 10 FDA inputs are every second record of the saved 20 (indices 0, 2, 4, ...), not a random sample; 5 runs per input is a small number.

### Limitations of this analysis

- Whether a field is present in the text is a regex heuristic, not a ground truth; the counts above were checked by reading the notice text of each missing case.
- One model, one day, US FDA text only; 5 runs show run-to-run variation, not accuracy.
- Cost of this analysis: 70 Claude calls, input 15580 / output 30680 tokens, cache read 125994, about $0.3677 (about $0.5936 without prompt cache).
