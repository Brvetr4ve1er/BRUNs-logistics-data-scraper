# Fully local field extraction from identity and civil-status photos (as of 22 December 2026)

Labels: **[M]** measured by a party with no stake in the winner. **[V]** vendor or author reporting on its own product. **[I]** my inference. Nothing was benchmarked for this note.

## What pipeline should we build?

### Takeaway
Stop asking a text-only LLM to interpret Tesseract output. Read the MRZ with a dedicated reader and prove it with check digits, read Arabic with a sub-1B document model, read French/Latin with PP-OCRv6, and use an LLM only to place already-read text into fields. Handwritten Arabic stays human-keyed.

### Cited Findings
- Ollama defaults to a 4k-token context below 24 GB VRAM, which likely explains today's truncation. Set `OLLAMA_CONTEXT_LENGTH` or `num_ctx` — [Ollama docs](https://docs.ollama.com/context-length)
- PaddleOCR-VL lists x64 CPU as supported and llama.cpp as a backend; vLLM, SGLang and FastDeploy do not run natively on Windows — [PaddleOCR docs](https://github.com/PaddlePaddle/PaddleOCR/blob/main/docs/version3.x/pipeline_usage/PaddleOCR-VL.en.md)

### Inferences (recommendation)

| Step | CPU-only (16 GB RAM) | With a GPU (12-16 GB VRAM) |
|---|---|---|
| 0. Gate and straighten | Reject blur/glare at capture; fix 90° turns; rectify only if tilt is 2° or more | Same |
| 1. MRZ | FastMRZ 3.1.1, plus a second read of the rectified strip (PP-OCRv6) | Same |
| 2. Latin text | PP-OCRv6 small via RapidOCR/ONNX | PP-OCRv6 medium |
| 3. Arabic text | PaddleOCR-VL-1.8 GGUF in llama.cpp, on field crops, queued in background | Same model, near-interactive, plus a second Arabic reader (MonkeyOCRv2 or OvisOCR3) on every page |
| 4. Fields | Label anchors and templates first. Qwen3.5-4B with JSON schema only for irregular layouts | Same, or a 9B-class model given image + OCR text |
| 5. Accept or review | Check digits, cross-field rules, two-reader agreement, calibrated threshold | Same, with more pages double-read |

- Run one model at a time on 16 GB.
- Reasonable **targets, not promises**:
  - Passport number, birth date and expiry: about 95% auto-verified on usable photos (basis: the 95.5% vendor result below).
  - Printed Arabic names: suggestion plus human confirmation until your own test set shows otherwise.
  - Handwriting: always human-keyed, with the crop beside the input box.

### Gaps
- No published CPU time for PaddleOCR-VL-1.8. I tried to time it on a 4-vCPU machine, but the session's permission system blocked the build. **Time it on the real PC before committing.**

## Which passport MRZ reader, and how do we know a read is right?

### Takeaway
FastMRZ 3.1.1 (Apache-2.0, 21 Nov 2026) should replace PassportEye and the `mrz` library. Check digits prove most of line 2 only. They never cover the name, nationality or sex, and they miss some look-alikes.

### Cited Findings
- **FastMRZ 3.x** was rewritten in November 2026: OpenCV detection, a 2.5 MB ONNX recogniser trained on synthetic MRZ data, no Tesseract. It covers TD1/TD2/TD3/visas, returns line boxes, and repairs characters guided by check digits [V] — [README](https://github.com/sivakumar-mahalingam/fastmrz)
- It was AGPL-3.0 until 3.1.1 relicensed it to Apache-2.0, so pin 3.1.1 or later — [changelog](https://github.com/sivakumar-mahalingam/fastmrz/blob/main/docs/changelog.md)
- **PassportEye is alive again**: 2.3.1, 23 Nov 2026, MIT. It still needs Tesseract, claims about 80% success on clearly visible MRZs, and may take 10+ seconds [V] — [PyPI](https://pypi.org/project/PassportEye/)
- **`mrz`**: last release 0.6.2, August 2020, **GPLv3** — [PyPI](https://pypi.org/project/mrz/)
- Small comparison (14 Dec 2026, 24 specimen documents): FastMRZ read all 18 full MRZs correctly; PassportEye missed about a third and failed on glare. The author sells a rival API, so FastMRZ's win is not self-serving — [DEV post](https://dev.to/aiengine/mrz-ocr-in-python-passporteye-vs-fastmrz-vs-an-api-57e5)
- Realistic ceiling: a commercial engine verified number, birth date and expiry on 95.5% of 266 real passports. The authors note about 1 wrong read in 10 passes a single check digit by chance. Their repair step changes one character at most, only when exactly one candidate passes [V] — [whitepaper](https://iapp.co.th/zh-CN/whitepapers/passport-ocr-benchmark-2026.pdf)
- Check digits use modulus 10 with weights 7-3-1; A-Z = 10-35; `<` = 0. MRZ names are "represented differently from those in the VIZ" — [ICAO 9303-3, 8th ed. 2021](https://www.icao.int/sites/default/files/publications/DocSeries/9303_p3_cons_en.pdf) (icao.int blocked me; read from [this copy](https://github.com/sivakumar-mahalingam/fastmrz/blob/v2.1.2/docs/9303_p3_cons_en.pdf))
- The passport composite digit covers line 2 positions 1-10, 14-20 and 22-43 only. The name field holds 39 characters; a letter in the last position means "treat as truncated" — [ICAO 9303-4 copy](https://github.com/sivakumar-mahalingam/fastmrz/blob/v2.1.2/docs/9303_p4_cons_en.pdf)
- ICAO's Arabic scheme is letter-by-letter and omits vowels (ع→E, ح→XH, ش→XSH, final ة→XAH, shadda doubles: عباس→EBBAS). ICAO counts 256 plausible Latin spellings for one sample name — [ICAO 9303-3 §6.C, App. B](https://www.icao.int/sites/default/files/publications/DocSeries/9303_p3_cons_en.pdf)

### Inferences
- **Blind spots (my arithmetic):** any swap whose values differ by a multiple of 10 passes at every weight: **G/6, L/1, E/4, U/0, A/0, K/`<`**, and `<`/0. O/0, I/1, B/8, S/5 and Z/2 are always caught as single errors.
- **Repair rule:** force letters or digits by position class first (dates and check digits are digits; names are letters). Then allow one substitution, only if exactly one candidate passes, and mark the field "repaired". Never alter a check digit to fit.
- **Cross-check rule:** auto-accept a number or date only if its check digit passes, the composite passes, and the visual zone agrees. Disagreement goes to review. This also catches edited MRZs, which the DEV test showed both libraries accept.
- **Names:** copy the Latin spelling printed on the passport; use MRZ line 1 as the comparison. Never generate a travel name from Arabic when a passport exists. Compare after removing accents, hyphens and spaces. If the MRZ contains `X` escapes, compare consonants only.

### Gaps
- No independent large benchmark of FastMRZ 3.x; 18 of 18 is still compatible with a true rate near 82% (95% interval).
- I found no authoritative source for how Algeria fills the MRZ optional field, or its transliteration convention. Check real specimens.

## Which text OCR engine for Arabic and French?

### Takeaway
No classic CPU engine reads photographed Arabic well enough. PP-OCRv6 is the best fit for French/Latin but has no Arabic. PaddleOCR's older Arabic model did badly in independent tests.

### Cited Findings
- Independent single-author test [M], 44 real Arabic scans/photos, October 2026, Apple M5 Pro — [arabic-ocr-bench](https://github.com/Antonhansel/arabic-ocr-bench/blob/main/results/2026-10-07-real-common/summary.md):

| Engine | Character error | Single-page photos | Numbers found | s/page |
|---|---|---|---|---|
| Surya 2 (VLM, Apple GPU) | 3.9% | 15.7% | 97.2% | 14.7 |
| EasyOCR 1.7.2 | 18.7% | 19.8% | 73.9% | 3.6 |
| Tesseract 5.5.2 | 19.7% | 38.1% | **32.1%** | 0.8 |
| PaddleOCR (Arabic PP-OCRv5) | 33.5% | 26.1% | 28.9% | 16.0 |

- It covered printed book and article pages, not ID cards or handwriting. Shrinking pages to 960 px brought PaddleOCR to 22.1% on a 96-page set — [same source](https://github.com/Antonhansel/arabic-ocr-bench/blob/main/results/2026-10-07-paddle960/summary.md)
- **PP-OCRv6** (June 2026, Apache-2.0): one model for 50 languages (Chinese, English, Japanese, 46 Latin-script), **no Arabic** — [PaddleOCR README](https://github.com/PaddlePaddle/PaddleOCR). End to end on a server Xeon 8350C: small 0.6 s/image, medium 1.4-3.3 s [V] — [paper](https://arxiv.org/abs/2606.13108)
- **Surya 2.5** (689M parameters, about 1.4 GB GGUF, CPU via llama.cpp): its own harder test gives Arabic 45.4% and French 90.9% pass rates [V] — [benchmarks](https://github.com/datalab-to/surya/blob/master/docs/benchmarks.md). **Weights are not free for everyone**: free for research, personal use and startups under $5M funding or revenue — [README](https://github.com/datalab-to/surya)
- Maintenance: RapidOCR 3.10.1 (8 Dec 2026, Apache-2.0) — [PyPI](https://pypi.org/project/rapidocr/); docTR 1.2.0 (24 Nov 2026, Apache-2.0) — [PyPI](https://pypi.org/project/python-doctr/); EasyOCR's last release was September 2024 — [PyPI](https://pypi.org/project/easyocr/)
- Windows' new OCR API runs "exclusively" on devices with an NPU and is described as more accurate than the legacy `Windows.Media.Ocr` — [Microsoft](https://learn.microsoft.com/en-us/windows/ai/apis/text-recognition)

### Inferences
- Tesseract finding a third of numbers explains much of today's pain: dates, act numbers and ID numbers are what you need most.
- Skip Windows OCR: no NPU here, and no evidence of Arabic support found.

### Gaps
- No Arabic model confirmed for docTR. No French phone-photo error rates found for PP-OCRv6.

## Which small vision-language models are realistic?

### Takeaway
PaddleOCR-VL-1.8 (3 Dec 2026) is the best paper candidate: 0.9B, Apache-2.0, official GGUF, highest reported Arabic. Its key numbers are three weeks old and vendor-run. Avoid GLM-OCR and DeepSeek-OCR for Arabic, although both are one click away in Ollama.

### Cited Findings
MDPBench tests 17 languages, with three phone photos per page. The score (0-100) mixes text, tables and reading order; it is not character accuracy. Unless marked, scores are from the [benchmark authors' leaderboard](https://github.com/Yuliang-Liu/MultimodalOCR/blob/main/MDPBench/README.md).

| Model | Size / download | Arabic | French | Licence | Runtime |
|---|---|---|---|---|---|
| [PaddleOCR-VL-1.8](https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.8-GGUF) | 0.9B / 1.8 GB unquantised GGUF | 94.2 [V] | 86.0 [V] | Apache-2.0 | llama.cpp; not in Ollama library |
| [OvisOCR3](https://huggingface.co/ATH-MaaS/OvisOCR3) | about 0.8B | 93.2* | 78.8* | Apache-2.0 | Community GGUFs |
| [MonkeyOCRv2-B](https://huggingface.co/zenosai/MonkeyOCRv2-B-Parsing) | 0.88B | 90.7† | 78.4† | Apache-2.0 | Transformers |
| [dots.mocr](https://huggingface.co/rednote-hilab/dots.mocr) | 3.0B | 83.3 | 70.1 | MIT | GPU advisable [I] |
| [chandra-ocr-2](https://huggingface.co/datalab-to/chandra-ocr-2) | 5.3B | 78.2 | 70.3 | OpenRAIL | GPU |
| [Qwen3-VL](https://ollama.com/library/qwen3-vl) | 2B 1.9 GB, 4B 3.3 GB, 8B 6.2 GB | 63.1 (8B) | 66.2 (8B) | Apache-2.0 | Ollama |
| [Qwen3.5](https://ollama.com/library/qwen3.5) | 2B 2.7 GB, 4B 3.3 GB, 9B 6.6 GB | 53.4 (9B) | 64.4 (9B) | Apache-2.0 | Ollama |
| [DeepSeek-OCR](https://ollama.com/library/deepseek-ocr) | 3B / 6.7 GB | 56.9 | 43.2 | MIT | Ollama |
| [GLM-OCR](https://ollama.com/library/glm-ocr) | 0.9B / 1.8 GB (Q8) | **21.7** | 76.2 | MIT | Ollama |

\*Run by the PaddleOCR team ([paper, tables 16-17](https://arxiv.org/abs/2612.04209)). †MonkeyOCR comes from the benchmark's own research group.

- Credibility check: PaddleOCR's own figure for version 1.6 Arabic (76.26) matches the leaderboard (76.2) — [model card](https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.8), [leaderboard](https://github.com/Yuliang-Liu/MultimodalOCR/blob/main/MDPBench/README.md)
- Open models lose 17.8% on average on photographed pages — [MDPBench paper](https://arxiv.org/abs/2603.28130)
- **CPU speed, closest evidence:**
  - A 1B handwriting OCR model: 53 s/page, 2.7 GB RAM, on 4 modern server vCPUs (Q4), against 2.3 s on a GPU. Quantising cost no accuracy. Most time is image encoding [V] — [model card](https://huggingface.co/tardellirs/Escriba-OCR-1B-GGUF)
  - A GLM-OCR fine-tune: about 260 s/page, 3.4 GB RAM, on 4 cores of an i7-6700 [V] — [model card](https://huggingface.co/fabriziosalmi/GLM-OCR-ita-GGUF)
- GPU speed: PaddleOCR-VL-1.8 reaches 4.34 pages/s on an A100 with concurrency [V] — [paper](https://arxiv.org/abs/2612.04209)
- KITAB-Bench (February 2025, dated): character error 0.54 Tesseract, 0.58 EasyOCR, 0.79 PaddleOCR, 1.20 Qwen2.5-VL-7B — [paper](https://arxiv.org/abs/2502.14949)
- Handwritten Arabic: trained line readers reach 7.76% character error on the KHATT test set — [Springer 2026](https://link.springer.com/article/10.1007/s44443-026-00970-6). Zero-shot, a 7B VLM scored 34.7% and Tesseract 63.9% on KITAB's KHATT subset. Giving a VLM both image and OCR text helps clean print but hurts when the OCR is badly wrong — [cross-dataset study](https://arxiv.org/abs/2608.22366)

### Inferences
- Expect **1-4 minutes per full page** for a 0.9B OCR model on an office CPU, much less on small crops. Queue it; never make the field user wait.
- On a 12 GB GPU, expect seconds per page. It buys speed and a second reader, not a better first read.
- Use general VLMs (Qwen, Gemma) for structuring, not for reading Arabic.

### Gaps
- No comparable Arabic scores found for Gemma 4 (Apache-2.0, E4B 6.6-9.5 GB in [Ollama](https://ollama.com/library/gemma4)), MiniCPM-V 4.6, Granite-Docling or SmolVLM.
- No CPU timing found for a 4B structuring model on office hardware.
- OmniDocBench does not test Arabic IDs, so I did not rank on it.

## Does JSON-schema output help, and how do we block invented values?

### Takeaway
Use schema-constrained output for shape, never as evidence of truth. Require a quoted source span per field and reject any value not found in the OCR text.

### Cited Findings
- Ollama accepts a JSON schema in `format` and advises repeating it in the prompt — [docs](https://docs.ollama.com/capabilities/structured-outputs). llama.cpp accepts `json_schema`; it silently skips unsupported features and defaults `additionalProperties` to false, partly to reduce hallucination — [grammar docs](https://github.com/ggml-org/llama.cpp/blob/master/grammars/README.md)
- Across five 0.6-4B models, constraints raised schema validity from 78.6-100% to 100%, and content accuracy usually rose too, but wrong values remained [M] — [arXiv 2609.23742](https://arxiv.org/abs/2609.23742)
- Contradicting result: on sub-3B models, hard schema decoding cost about 43.5 points of accuracy on a tool-call task — [arXiv 2605.26128](https://arxiv.org/abs/2605.26128). "Draft first, constrain second" is a proposed fix — [GenSIE 2026](https://ceur-ws.org/Vol-4273/GenSIE2026_paper5.pdf)

### Inferences
- Schema per field: `{value, source_text, line_id}`, all nullable. Always allow null, or the grammar forces an invention.
- In code: `source_text` must occur in the cited OCR line; `value` must derive from it by a fixed rule (date parsing, digit normalisation); otherwise set null and send to review. Store the line's box so the reviewer sees the crop.

## How do we get confidence that means something?

### Takeaway
Rank evidence: arithmetic proof, then agreement between independent readers, then cross-field consistency, then calibrated model scores. Do not ask the model how sure it is and trust the answer.

### Cited Findings
- ConfBench (August 2026): open models are poorly calibrated. Gemma 3-12B scored calibration error 0.31-0.36 and ranking quality (AUROC) 0.58-0.64, where 0.5 is chance. Image + OCR text was the best input. Whether self-reported or token-probability scores work better depends on the model — [arXiv 2608.01792](https://arxiv.org/abs/2608.01792)
- Re-reading slightly transformed crops and releasing only on consensus cut Gemma 3's character error from 7.4% to 3.7% while keeping 94.9% of outputs, at about 4.5× the compute. At similar coverage it beat confidence thresholds on most tests (scene text only) — [arXiv 2603.19790](https://arxiv.org/abs/2603.19790)
- Ollama and llama.cpp both expose token log-probabilities — [Ollama API](https://docs.ollama.com/api/chat), [llama.cpp server](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
- **The Algerian national number is a strong cross-check.** Its 18 digits encode sex/birth flags (2), registration year (3), commune or country code (4), birth-certificate number (5), register series (2) and a control key (2). It must appear on civil-status extracts and identity documents — [Decree 23-316, arts. 5-6](https://almanach-dz.com/index.php?fiche=10238&op=fiche). The key algorithm is reportedly unpublished — [validator project](https://github.com/publicprojects-io/al-jazair-al-raqm-al-tarifi-al-watani)

### Inferences
- **Levels:** A = check digit + second source agree; B = two independent readers agree exactly and rules pass; C = one reader; D = conflict, repair or handwriting. Auto-accept A; accept B only after calibration; review C and D.
- Independence matters: two prompts to one model are not two readers. PP-OCRv6 and PaddleOCR-VL share a vendor and perhaps training data.
- Match the national number against the certificate number and registration year. Never use it to fill a missing field.
- Calibrate per field type. Plot error among auto-accepted fields against share auto-accepted, then choose the threshold from the error you can tolerate (for example 0.5% on passport numbers).

## How do we build a small, lawful evaluation set?

### Takeaway
Start with 50 passports and 50 of each other type for engineering decisions, and grow toward 300 fields per critical field type before allowing silent auto-accept. No public dataset covers Algerian civil-status documents.

### Cited Findings
- **MIDV-2020**: 72,409 annotated images of mock IDs with artificial data. Tesseract 4 got only 10-39% of field strings fully right, even with perfect cropping [M] — [paper](https://arxiv.org/abs/2107.00396)
- **DocXPand-25k**: synthetic IDs; data CC BY-**NC**-SA (no commercial use), generator code MIT — [repository](https://github.com/QuickSign/docxpand)
- **IDNet**: 597,900 synthetic US/European IDs; Zenodo lists CC0 for the part I checked — [Zenodo](https://zenodo.org/records/13855175)

### Inferences
- **Sample-size arithmetic:** zero errors in 50 reads only proves error below about 6%; in 100, below 3%; in 300, below 1%. 27/30 correct means anywhere from 74% to 97%.
- **Composition per type:** at least a third poor photos (glare, tilt, low light), several phones, old and new layouts, printed and handwritten tracked separately. Double-key the truth; a third person settles differences.
- **Make your own mock documents:** invented names and numbers on blank self-made layouts, printed, folded and photographed. Use them for regression tests and developer machines. Keep the real set small, encrypted, on the office PC, scored in place.
- **Metrics:** exact match per field (primary); character error for names in each script; MRZ verified rate; **silent error rate** (wrong *and* auto-accepted); share sent to review; invented-value rate; seconds per document. Reviewer corrections become new labelled data.

### Gaps
- MIDV-2020's licence was not stated in what I read; check before use.

## Which image pre-processing measurably helps?

### Takeaway
Fix rotation and real tilt, optionally sharpen, and stop there. Binarising and denoising hurt VLM reading of Arabic. The best improvement is retaking a bad photo.

### Cited Findings
- On Arabic handwriting line images with a 7B VLM, sharpening cut character error 4.5% (relative). CLAHE contrast (+1.3%), denoising (+2.8%), binarisation (+3.4%) and combinations (up to +6.5%) made it worse [M] — [arXiv 2608.22366, table 14](https://arxiv.org/abs/2608.22366)
- Rectifying pages tilted under 2° helped no better than chance; at 2° or more, at least 87% became straighter. A wrong 90° turn hurts far more than no correction, so they skip it below 0.9 confidence [V] — [PaddleOCR-VL-1.8 paper §2.2.2](https://arxiv.org/abs/2612.04209)

### Inferences
- Keep the original colour image; give Tesseract-era clean-up only to Tesseract.
- Gate at capture: four corners visible, sharpness above a threshold tuned on your set, no saturated patch over the MRZ, and MRZ check digits passing. A failed MRZ is the most useful "retake" signal.

### Gaps
- I found no controlled study quantifying gains from blur/glare rejection on ID photos. Measure it on your own set.
