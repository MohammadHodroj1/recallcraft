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
