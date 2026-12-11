# ASR Human Review Status & Benchmark Integrity Audit

**Date:** 2026-12-09  
**Review Sheet:** `docs/sprint-3/ASR_MODEL_HUMAN_REVIEW.csv`  
**Review Protocol:** `docs/sprint-3/ASR_HUMAN_REFERENCE_REVIEW_GUIDE.md`  
**Audit Scope:** B3 33-clip corpus (`ashi_b3_handoff.json`), `evaluation.py`, `quality_report.py`, `scripts/benchmark_b3_models.py`, and stored benchmark artifacts (`transcription_model_comparison.json` / `.csv`).

---

## 1. Human Reference Review Status Summary

| Metric | Value | Notes |
|---|---:|---|
| **Total B3 Clips** | **33** | `11` unique recordings x `3` noise levels (`11 clean`, `11 medium` @ `8.0 dB` SNR, `11 high` @ `1.0 dB` SNR) |
| **Calibration Pre-Verified References (`VERIFIED`)** | **6** (`18.18%`) | `B3-CAL-01_{clean,medium,high}`, `B3-CAL-02_{clean,medium,high}` (`REPO_HUMAN_VERIFIED_REF`) |
| **Provisional Unverified References (`UNVERIFIED`)** | **27** (`81.82%`) | `PUMP-01/02`, `MOT-01/02/03`, `COMP-01/02/03/04` (`PROVISIONAL_SOURCE_SCRIPT_UNVERIFIED`) |
| **Ashi Formal Review Sign-Off Completed** | **0 / 33 (`0.0%`)** | All `33` rows currently carry `reviewer_status = PENDING_ASHI_REVIEW` in `ashi_b3_handoff.json` & CSV |
| **Benchmark Ground-Truth Readiness** | **NOT YET COMPLETE** | Provisional 33-clip WER metrics cannot be treated as final accuracy ground truth until `27 / 27` equipment clips are signed off |

---

## 2. Human Review CSV Audit Findings & Fix Applied

Inspection of `ASR_MODEL_HUMAN_REVIEW.csv` against `ashi_b3_handoff.json` and `transcription_model_comparison.json` confirmed:
- **Verified Cleanly:** All `33` clips are present, `6` `VERIFIED` / `27` `UNVERIFIED` flags match `ashi_b3_handoff.json` exactly, all `33` audio paths exist on disk, `0` silent changes were made to `current_reference_transcript`, and every clip has predictions from all `6` non-thread-sweep runs (`fast`, `tiny`, `base`, `fast_prompted`, `tiny_prompted`, `base_prompted`).
- **Gaps Identified & Remediated in `write_human_review_csv()` + `ASR_MODEL_HUMAN_REVIEW.csv` (without altering source references or stored comparison metrics):**
  1. **Empty vs. Missing Ambiguity Fixed:** Previously `B3-COMP-02_high` and `B3-COMP-04_high` (`fast_prompted`, `status=EMPTY`) rendered as blank CSV cells identical to missing predictions. They now render explicitly as `[EMPTY_OUTPUT]` (`empty_output_models`) vs `[MISSING_PREDICTION]` (`missing_prediction_models`).
  2. **Traceable Ambiguity & Term Breakdown Added:** Separated `expected_ref_industrial_terms` (100% derived from `current_reference_transcript`), `industrial_terminology_needing_confirmation` (now specifies `missed_by: <models>` rather than collapsing `tiny` misses into a generic `(missed)` tag), `predicted_non_ref_industrial_terms` (flags prompt/model intrusions), `baseline_fast_divergent_tokens` (separates `fast` substitution errors in `uncertain_words` from `hinglish_spelling_variants_in_ref`), and `hallucination_or_loop_models`.
  3. **Review Sign-Off Workflow Columns Added:** Added `source_sample_id`, `snr_db`, `duration_seconds`, `review_priority`, `reviewer_status`, `reviewer_decision`, `approved_human_transcript`, `inaudible_or_uncertain_spans`, `reviewer_notes`, `reviewed_by`, and `reviewed_at` (all unverified sign-off cells left blank for Ashi).

---

## 3. Clips Requiring Special Attention & Recommended Review Order

### Recommended Order of Review
Review grouped by `source_sample_id` (`clean` first, then `medium` and `high`), following these priority tiers (`review_priority` column):

1. **Tier 1 — Clean Equipment Clips (`P1_CLEAN_SOURCE_VERIFY`, `9` clips) [Review These FIRST]:**
   Establishes the exact spoken baseline for all 27 equipment clips before noise is mixed in:
   - **`B3-MOT-03_clean`** *(Critical check)*: Provisional ref ends `"aur bearing garam. Install ke baad se."`, but **both** `fast` and `fast_prompted` omitted `"garam"` (`"aur bearing install ke baad se"`), and `base` heard `"After installing them"`. Confirm whether `"garam"` was actually spoken in `MOT_017.m4a`.
   - **`B3-PUMP-02_clean`**: Provisional ref has `"badh gayi hai"`, while `fast` and `fast_prompted` both transcribed `"badh rahi hai"`. Confirm exact tense spoken in `PUMP_014.mp3`.
   - **`B3-COMP-01_clean`**: `fast` opens with `"Haan, compressive pressure..."` whereas provisional ref starts `"Compressor ka pressure..."`. Confirm whether `"Haan"` was spoken in `COMP_001.m4a`.
   - **`B3-MOT-02_clean`**: Provisional ref has `"drive-end bearing"` and `"relubrication"`; `fast` outputs `"driving bearing"` and splits `"re lubrication"` (making `"lubrication"` appear in `predicted_non_ref_industrial_terms`). Confirm exact pronunciation & spacing convention.
   - Also verify: **`B3-PUMP-01_clean`** (`"jhatka sa"` / `"badhti"`), **`B3-MOT-01_clean`** (`"me"` / `"badh gayi"` / `"rehti"`), **`B3-COMP-02_clean`** (`"External fins saaf hain"`), **`B3-COMP-03_clean`**, **`B3-COMP-04_clean`**.

2. **Tier 2 — Empty Outputs, Repetition Loops & Prompt Hallucinations (`P2_EMPTY_OR_FAST_HALLUCINATION`, `6` clips):**
   - **`B3-COMP-02_high` & `B3-COMP-04_high`**: `fast_prompted` returned `[EMPTY_OUTPUT]` (`status=EMPTY`); `base_prompted` echoed `"Excellent."` (`B3-COMP-02_high`).
   - **`B3-COMP-01_high`**: `fast_prompted` hallucinated `"pump pump pump..."` (14x) on a **compressor** clip; `fast` looped `"test ke"`.
   - **`B3-MOT-02_high`**: `fast` looped `"paintis"` (~26x); `fast_prompted` / `base_prompted` looped `"bearing"`.
   - **`B3-MOT-03_high`**: `fast_prompted` looped `"vibration"` 4x; `base_prompted` hallucinated `"gearbox"` + `"acceleration diagram"` loop; `tiny_prompted` inserted `"discharge, temperature"`.
   - **`B3-COMP-02_medium`**: `fast` looped `"gas, gas..."`; `base_prompted` hallucinated `"centrifugal"`, `"valve"`.

3. **Tier 3 — High-WER Noisy Equipment Clips (`P3_HIGH_WER_NOISY`, `4` clips):**
   - **`B3-PUMP-01_high`** (`base_prompted` echoed `"pump, mechanical seal, bearing, shaft, pump, mechanical seal bearing."`), **`B3-MOT-01_high`**, **`B3-COMP-03_medium`**, **`B3-COMP-03_high`** (`base_prompted` echoed `"centrifugal pump, mechanical seal bearing."`).

4. **Tier 4 — Remaining Noisy Equipment Clips (`P4_STANDARD_NOISY_CHECK`, `8` clips):**
   - `B3-PUMP-01_medium`, `B3-PUMP-02_medium`, `B3-PUMP-02_high`, `B3-MOT-01_medium`, `B3-MOT-02_medium`, `B3-MOT-03_medium`, `B3-COMP-01_medium`, `B3-COMP-04_medium`.

5. **Tier 5 — Calibration Spot-Check (`CAL_VERIFIED_SPOT_CHECK`, `6` clips):**
   - `B3-CAL-01_{clean,medium,high}`, `B3-CAL-02_{clean,medium,high}` (`tiny_prompted` flagged on `B3-CAL-02_clean` loop and `B3-CAL-02_medium` `"pump"` hallucination). Log Ashi sign-off status cleanly.

---

## 4. Benchmark Integrity Audit (Evaluator & Results)

Independent recomputation from all `264` clip rows in `transcription_model_comparison.json` confirmed **zero arithmetic mismatches (`diffs = 0`)**:
- `corpus_wer_strict_all_33`, `corpus_wer_hinglish_equiv_all_33`, `calibration_6_corpus_wer_verified`, per-clip `wer`, `cer` (`character_error_rate`), `technical_vocabulary_accuracy`, `avg_latency_s`, `p50_latency_s`, `p95_latency_s`, `avg_rtf`, and `total_failures` match recomputation identically (`264 / 264` rows).
- **Within-Model Prompt-Ablation Parity Verified:** For each baseline/prompted pair (`fast` vs `fast_prompted`, `tiny` vs `tiny_prompted`, `base` vs `base_prompted`), the benchmark ran identical audio files, exact same model weights, `cpu_threads=4`, `beam_size=5`, `temperature=0.0`, `vad_filter=True`, identical per-model `vad_parameters`, and identical `normalize_text` scoring rules.

### Documented Structural Limitations & Inconsistencies Found

1. **Cumulative Process Peak RAM Attribution (`peak_memory_mb`):**
   On Windows, `get_memory_mb()` queries `K32GetProcessMemoryInfo().PeakWorkingSetSize` for the **entire sequential Python process**. Because `8` configs ran in one process, later smaller models inherited an earlier model's high-water mark (e.g., `tiny` inherits `fast`'s `368.69 MB`, `fast_t6` inherits `base`'s `429.86 MB`, `tiny_prompted` inherits `fast_prompted`'s `468.82 MB`). `working_memory_mb` reflects post-run RSS; true per-model peak RSS requires isolated subprocess execution.
2. **Cross-Profile `vad_parameters` Mismatch (`hinglish` vs `default`):**
   `TranscriptionConfig.hinglish("fast")` sets `vad_parameters={"onset": 0.35, "offset": 0.25, "min_silence_duration_ms": 500, "speech_pad_ms": 400}`, whereas stock `default` (`tiny`, `base`) uses `{"min_silence_duration_ms": 500}`. Within-pair prompt ablations are fair, but `fast` vs `tiny`/`base` differ in VAD thresholds/padding in addition to model weights.
3. **`HINGLISH_SPELLING_EQUIVALENTS` Map Quirk & Omissions:**
   `benchmark_b3_models.py` contains two identity no-op entries (`"karne": "karne"`, `"garam": "garam"`), maps `"me" -> "mein"` and `"lie" -> "liye"` across all outputs (which can rewrite English `"me"`/`"lie"` in stock English predictions), and omits observed corpus variants (`gai`/`gayi`, `rahti`/`rehti`, `bada`/`badha`, `dhool`/`dool`).
4. **Unigram-Only & Recall-Only `technical_term_metrics()`:**
   Checks exact unigram token presence against `INDUSTRIAL_VOCAB_TERMS`. It misses multi-word compounds (`"mechanical seal"`), splits (`"relubrication"` -> `"re lubrication"` counted as missing `"relubrication"`), inflections (`"vibrations"` vs `"vibration"`), and **does not penalize false-positive prompt insertions** (`technical_vocabulary_accuracy` rose even when models hallucinated extra technical terms).
5. **Empty Output & Prompt-Echo Blindness in Hallucination/Script Metrics:**
   `detect_hallucination_or_loop()` returns `False` on empty outputs (`B3-COMP-02_high`, `B3-COMP-04_high` on `fast_prompted`) and misses short verbatim prompt echoes (`"centrifugal pump, mechanical seal bearing."` on `base_prompted`), while `classify_output_script("")` returns `("empty", 0.0)`, dragging `fast_prompted`'s `roman_hinglish_consistency` to `0.9394` without reporting `empty_output_rate` separately (`2/33 = 6.06%`).
6. **No Unmeasured Warmup Clip:**
   `B3-CAL-01_clean` is the first clip timed after `_load_model()`, so its latency includes first-inference runtime warm-up.

---

## 5. Prompt-Induced Hallucination Analysis & Pre-Production Validation Strategy

*(Production behavior is **not** modified at this stage; this establishes the guardrail bar before any prompt configuration is promoted.)*

### Observed Evidence from Ablation Runs
Adding `INDUSTRIAL_INITIAL_PROMPT` + `INDUSTRIAL_HOTWORDS`:
- **Helped `fast` on clean/medium tech vocabulary** (`tech_vocab_acc 0.4222 -> 0.5778`, `all33_WER 0.5360 -> 0.4578`), **but** raised non-reference prompt-term intrusions from `1` clip (`B3-MOT-02_clean`: `"lubrication"` from split `"relubrication"`) to **`4` clips** (notably `"pump pump pump..."` on `B3-COMP-01_high` and `"shaft"` on `B3-MOT-03_medium`) and triggered **`2` `[EMPTY_OUTPUT]` regressions** (`B3-COMP-02_high`, `B3-COMP-04_high`).
- **Severely degraded `tiny_prompted`** (`cal6_WER 1.0042 -> 1.6582`, `hallucination_rate 0.1212 -> 0.2424`, non-ref intrusions on `6` clips including `"pump"` on `B3-CAL-02_medium`).
- **Caused verbatim prompt recitation on `base_prompted`** (`6` intrusion clips, reciting `"pump, mechanical seal, bearing, shaft..."` on `B3-PUMP-01_high` and `"centrifugal pump, mechanical seal bearing."` on `B3-COMP-03_high`).

### Candidate Mitigations & Validation Strategy
Before enabling any domain prompt in production, require passing thresholds across **both** Technical Term Recall **and** Technical Term Precision (zero false insertions), plus an explicit **6-category adversarial test suite**:

| Test Bucket | What It Tests | Acceptance Gate |
|---|---|---|
| **1. Noisy Speech (`8 dB` / `1 dB` SNR)** | Multi-equipment recordings with factory noise (`B3` noisy subset). | Non-reference prompt term intrusion rate <= unprompted baseline; `[EMPTY_OUTPUT]` rate does not exceed baseline by > `3%`. |
| **2. Unseen Equipment Names** | Spoken logs mentioning equipment **absent** from the prompt (e.g., *boiler, turbine, heat exchanger, cooling tower, conveyor belt*). | Zero forced substitutions toward prompt nouns (*pump*, *compressor*, *mechanical seal*). |
| **3. Similar-Sounding Technical Terms** | Acoustic confusables (*coupling* vs *covering*/*cooling*, *axial* vs *actual*/*exil*, *drain* vs *train*/*rain*, *fins* vs *files*, *seal* vs *steel*). | Prompt must not flip unrelated words (*"covering"*, *"actual"*) into false prompt terms when the audio clearly says another word. |
| **4. Short Incomplete Utterances (`<4s`)** | Abrupt technician voice notes (*"Drain valve..."*, *"Bearing check..."*). | Decoder must transcribe only audible words without auto-completing unuttered prompt clauses (*"...mechanical seal, vibration, shutdown"*). |
| **5. Pure Silence & Background Noise** | Zero-speech industrial noise clips (`1–5 dB` floor). | **0%** prompt-phrase emission (`[EMPTY_OUTPUT]` cleanly returned via VAD / `no_speech_prob` gating). |
| **6. Hinglish Code-Switching** | Hindi syntax framing English nouns (*"motor garam ho raha hai"*, *"pressure dheere dheere"*). | Preserve Hindi grammar + Roman consistency (`= 1.0` on non-empty speech) while gating prompting **off** for generic `tiny`/`base` profiles and testing `hotwords`-only vs short-prompt variants with `condition_on_previous_text=False`. |

---

## 6. Exact Next Steps After Ashi's Human Validation

1. **Human Sign-Off:** Ashi completes review of all `33` rows in `docs/sprint-3/ASR_MODEL_HUMAN_REVIEW.csv` (`reviewer_status = APPROVED_BY_ASHI`, `approved_human_transcript`, `reviewer_decision`) following `docs/sprint-3/ASR_HUMAN_REFERENCE_REVIEW_GUIDE.md`.
2. **Validate Coverage:** Confirm `27 / 27` provisional equipment rows and `6 / 6` calibration rows have non-empty `approved_human_transcript` (excluding any explicitly documented `INAUDIBLE` clips) without altering the original B3 source archive.
3. **Create Verified Evaluation Handoff JSON:** Export a new validated manifest (e.g. `services/ai-engine/data/b3_noisy_eval/handoff/b3_human_verified_handoff.json`) mapping each clip's `reference_transcript` to Ashi's `approved_human_transcript` and `reference_status = "APPROVED_BY_ASHI"` / `"REPO_HUMAN_VERIFIED_REF"`.
4. **Pre-Download Remaining Candidates:** Download `base_hinglish`, `small`, `medium`, `large_v3_turbo`, and `accurate` (`Hub84`) individually per `docs/sprint-3/ASR_MODEL_AVAILABILITY.md`.
5. **Re-Run Full Benchmark on Approved References:**
   From `services/ai-engine`:
   ```powershell
   python scripts/benchmark_b3_models.py `
     --handoff-json data/b3_noisy_eval/handoff/b3_human_verified_handoff.json `
     --threads 4 6 8 `
     --prompt-ablation `
     --offline `
     --human-review-csv ../../docs/sprint-3/ASR_MODEL_HUMAN_REVIEW_VERIFIED.csv
   ```
   *(Run per-model isolated subprocess measurements when finalizing host RAM budgets so `PeakWorkingSetSize` is not carried across models.)*
