# ASR Human Reference Review Guide (B3 Corpus)

**Reviewer:** Ashi Jain (Domain 3)  
**Target Spreadsheet:** `docs/sprint-3/ASR_MODEL_HUMAN_REVIEW.csv` (`33` clips: `6` `VERIFIED` calibration + `27` `UNVERIFIED` provisional equipment scripts)  
**Audio Root:** `services/ai-engine/` (resolve every `audio_path` relative to `services/ai-engine/`)

---

## 0. Golden Rules (Read Before Listening)

1. **Audio Is the Only Ground Truth:** Write **only what the speaker actually said** in the audio file. Never invent unspoken words, silently repair spoken grammar, or copy words from `current_reference_transcript` if the audio disagrees.
2. **Preserve Original Inputs:** Do **not** modify `current_reference_transcript`, source audio files, or `ashi_b3_handoff.csv` / `ashi_b3_handoff.json` directly. Record all review outputs in the dedicated review columns at the right side of `ASR_MODEL_HUMAN_REVIEW.csv`:
   - `reviewer_status`
   - `reviewer_decision`
   - `approved_human_transcript`
   - `inaudible_or_uncertain_spans`
   - `reviewer_notes`
   - `reviewed_by`
   - `reviewed_at`

---

## 1. How to Listen to Each Original Audio Clip

1. Open the audio file at `services/ai-engine/<audio_path>` (for example, `tests/transcription/fixtures/PUMP_011.mp3` or `data/b3_noisy_eval/audio/high/B3-PUMP-01_high.wav`) using headphones in a quiet environment.
2. **Always review by `source_sample_id` in `clean -> medium -> high` order** (for example: `B3-PUMP-01_clean`, then `B3-PUMP-01_medium`, then `B3-PUMP-01_high`).
   - All `medium` (`8.0 dB` SNR) and `high` (`1.0 dB` SNR) clips are noisy versions derived from the same base voice recording as their corresponding `clean` clip. Verifying the `clean` clip first tells you the exact true spoken utterance before noise masks segments.
3. **Blind First Listen:** Play the `clean` clip once at `1.0x` speed **before** reading `current_reference_transcript` or any `pred_*` column, and jot down what you actually hear. Replay uncertain spans at `0.75x` if needed.

---

## 2. How to Compare Against Model Predictions

After your blind first pass, inspect:
- `current_reference_transcript` (the existing reference — either `REPO_HUMAN_VERIFIED_REF` or `PROVISIONAL_SOURCE_SCRIPT_UNVERIFIED`)
- Individual model outputs: `pred_fast`, `pred_fast_prompted`, `pred_tiny`, `pred_base`, `pred_tiny_prompted`, `pred_base_prompted`
- Structured `model_predictions` JSON and diagnostic columns:
  - `empty_output_models`: lists models that completed inference with empty speech output (`[EMPTY_OUTPUT]` in `pred_*`, e.g., `fast_prompted` on `B3-COMP-02_high` and `B3-COMP-04_high`).
  - `missing_prediction_models`: lists any model lacking a benchmark row (`[MISSING_PREDICTION]`). Empty outputs and missing predictions are explicitly separated.
  - `hallucination_or_loop_models`: models exhibiting repetition loops (`"paintis paintis..."`, `"pump pump..."`, etc.) or extreme length blowups.
  - `baseline_fast_divergent_tokens`: tokens where baseline `fast` diverged from `current_reference_transcript` in the original handoff.

**Important:** Model predictions are **listening aids only**, never authority. Notice that `tiny` and `base` frequently translate Hindi into broken English (`"in the middle of the car"`), while `*_prompted` models can hallucinate prompt vocabulary (`"centrifugal pump, mechanical seal, bearing"`).

---

## 3. How to Identify Incorrect Technical Terminology

1. Check `expected_ref_industrial_terms` (industrial keywords derived strictly from `current_reference_transcript`) and `industrial_terminology_needing_confirmation` (which flags which models missed each term, e.g., `pump (missed_by: tiny)`).
2. Check `predicted_non_ref_industrial_terms` (industrial/prompt words appearing in model outputs that are **not** in `current_reference_transcript`).
   - Listen closely whenever `fast` or `*_prompted` introduces or drops a technical term (e.g., `B3-MOT-03_clean` missing `"garam"` in `fast` & `fast_prompted`, or `B3-COMP-01_high` outputting `"pump"` on a compressor clip).
   - Confirm whether the term was truly spoken in audio or inserted/corrupted by the model.

---

## 4. Handling Hinglish, English Technical Words, Numbers, and Equipment Names

1. **Roman Script Only:** Write all transcripts in standard Roman-script Hinglish (no Devanagari characters), matching the calibration clips (`B3-CAL-01`, `B3-CAL-02`).
2. **English Technical Terms:** Keep standard English technical spelling when spoken as English words:
   - `pump`, `motor`, `compressor`, `bearing`, `drive-end`, `coupling`, `coupling guard`, `mechanical seal`, `discharge valve`, `differential pressure`, `separator element`, `oil cooler`, `external fins`, `oil sludge`, `mounting bolt`, `axial vibration`, `relubrication`, `downstream line`, `receiver`, `drain`, `current`, `load`, `speed`, `rattling`, `squeal`.
3. **Hindi / Hinglish Function & Content Words:** Preserve the speaker's actual Hindi words and tense/grammar (`badh gayi hai` vs `badh rahi hai`, `rehti hai`, `dheere dheere`, `kyunki`, `paani`). Follow consistent Roman Hinglish spelling matching the existing corpus style (`mein`/`me`, `nahin`/`nahi`, `zyada`, `dheere`, `awaaz`, `kaafi`) and record any spelling-standardization choice in `hinglish_spelling_variants_in_ref` / `reviewer_notes`.
4. **Numbers & Equipment Identifiers:**
   - Write spoken numbers faithfully (digits or words matching spoken delivery consistently across the dataset).
   - **Never** insert unpronounced equipment IDs or metadata (such as `EQ-PUMP` or `CASE-PUMP-014`) into `approved_human_transcript`. Record only spoken equipment names (`"Pump"`, `"Motor"`, `"Compressor"`).

---

## 5. Preserving Original Spoken Meaning

- Keep spoken Hindi-English code-switching intact. Do **not** translate Hinglish utterances into pure English.
- Keep genuinely spoken conversational fillers or openers if audible on the clip (for instance, verify whether `"Haan"` was actually spoken at the start of `B3-COMP-01_clean`).
- Do **not** drop hesitations, qualifiers (`"sa"`, `"thodi"`, `"lagta hai"`, `"ka shak hai"`), or negative particles (`"nahi"`, `"nahin"`).

---

## 6. Marking Uncertain or Inaudible Speech

- **No Guessing Rule:** Never guess masked words when noise obscures speech (`medium` `8 dB` / `high` `1 dB` SNR).
- **For noisy variants (`_medium` / `_high`) when the `_clean` clip is clear:**
  - Verify whether the noisy clip contains the exact same speech segment mixed with noise (not clipped or truncated).
  - If the underlying utterance is confirmed from the verified clean clip and no audio words were dropped by editing, record the verified clean transcript in `approved_human_transcript`, note in `inaudible_or_uncertain_spans` which span was acoustically masked by noise (e.g., `02.4s-06.0s heavily masked at 1dB SNR; speech verified via <source>_clean`), and set `reviewer_decision = APPROVE_AS_IS` or `CORRECT_TRANSCRIPT` (or `PARTIALLY_INAUDIBLE` if you are judging clip-level intelligibility).
- **If the clean clip itself has unclear or clipped speech:**
  - Mark `[inaudible]` inline in `approved_human_transcript` at that exact span **or** document the time range in `inaudible_or_uncertain_spans`, and set `reviewer_decision = PARTIALLY_INAUDIBLE` or `INAUDIBLE`.

---

## 7. Distinguishing an ASR Error from an Incorrect Provisional Reference

| Evidence When Listening to Clean Audio | Classification | Action for `approved_human_transcript` |
|---|---|---|
| Audio matches `current_reference_transcript`; one or more `pred_*` models got words wrong (e.g., `"khat-khat awaaz"` -> `"ghat ghat aavaaz"`, `"drain"` -> `"train"`). | **ASR Error** | Copy `current_reference_transcript` unchanged; set `reviewer_decision = APPROVE_AS_IS`. |
| Audio clearly differs from `current_reference_transcript` (e.g., speaker actually omitted `"garam"`, or said `"badh rahi hai"` instead of `"badh gayi hai"`, or added `"Haan"`). | **Incorrect / Incomplete Provisional Reference** | Write the true spoken words in `approved_human_transcript`; set `reviewer_decision = CORRECT_TRANSCRIPT` and describe the diff in `reviewer_notes`. |
| Benign spelling difference only (`"me"` vs `"mein"`, `"nahi"` vs `"nahin"`) between audio and provisional ref. | **Orthographic Convention** | Keep or standardize spelling consistently, noting it in `reviewer_notes`. Never fabricate unseen words. |

---

## 8. Approving a Final Human-Verified Transcript

For each row in `docs/sprint-3/ASR_MODEL_HUMAN_REVIEW.csv`, complete all 7 review fields:

1. `reviewer_status`: Set to `APPROVED_BY_ASHI` (or `BLOCKED_INAUDIBLE` if unusable).
2. `reviewer_decision`: Choose one of:
   - `APPROVE_AS_IS` (audio confirms `current_reference_transcript` word-for-word)
   - `CORRECT_TRANSCRIPT` (provisional reference differed from spoken audio; true spoken text recorded)
   - `PARTIALLY_INAUDIBLE` (clear parts transcribed; uncertain span explicitly marked)
   - `INAUDIBLE` (speech cannot be reliably verified)
3. `approved_human_transcript`: Exact verified Roman Hinglish transcript (leave blank **only** if `INAUDIBLE`).
4. `inaudible_or_uncertain_spans`: Timestamp/phrase range of masked/unclear speech, or `none`.
5. `reviewer_notes`: Specific evidence (e.g., `"Verified against PUMP_011.mp3; speaker omitted 'garam'"` or `"Approved as-is; fast misheard 'drain' as 'train'"`).
6. `reviewed_by`: `Ashi Jain`
7. `reviewed_at`: ISO date (`YYYY-MM-DD`)

A reference transcript becomes eligible for **final ground-truth WER/CER production ranking** only after `reviewer_status = APPROVED_BY_ASHI` and `approved_human_transcript` is non-empty.
