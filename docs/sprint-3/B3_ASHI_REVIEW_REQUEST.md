# B3 — Human Review & Labelling Request to Ashi Jain

**From:** Ujjwal Pandey (Domain 3 — AI & Intelligent Retrieval, Task B3)  
**To:** Ashi Jain (Domain 3 — B1/B2/B3 Review & Extraction Labelling)  
**Date:** 2026-12-09  
**Dataset Root:** `services/ai-engine/data/b3_noisy_eval/`  
**Status:** Dataset & raw Whisper outputs ready; **0 human-verified equipment labels yet** (`review_status = "PENDING_ASHI_REVIEW"` on all `33` rows). Ashi's annotations have not been modified or pre-completed.

---

## 1. Automated Consistency Verification of Handoff Package (Verified)

A cross-check across all four B3 dataset artifacts and disk audio files confirmed:
- **`33` matching sample IDs** (`6` calibration + `27` equipment samples) across:
  - `services/ai-engine/data/b3_noisy_eval/sample_manifest.json`
  - `services/ai-engine/data/b3_noisy_eval/handoff/ashi_b3_handoff.json` (`items`, `total_samples: 33`)
  - `services/ai-engine/data/b3_noisy_eval/handoff/ashi_b3_handoff.csv` (`33` data rows, `16` columns)
  - `services/ai-engine/data/b3_noisy_eval/predictions/whisper_outputs.json` (`33` records)
- **`0` diffs** across `source_sample_id`, `equipment_category`, `noise_condition`, `reference_status`, `reference_transcript`, `whisper_prediction`, `review_status`, and `audio_file` / `audio_path`.
- **`0` missing audio files** on disk under `services/ai-engine/`.
- **Status breakdown verified:**
  - `reference_status`: `6` rows `REPO_HUMAN_VERIFIED_REF` (`B3-CAL-01`, `B3-CAL-02`), `27` rows `PROVISIONAL_SOURCE_SCRIPT_UNVERIFIED` (`9` clean equipment sources × `3` conditions).
  - `review_status`: `33/33` rows currently `PENDING_ASHI_REVIEW`.

---

## 2. Which Audio Files Require Human Listening

Listen primarily to the **`9` clean equipment source recordings** (rows in `ashi_b3_handoff.csv` where `noise_condition == "clean"` and `reference_status == "PROVISIONAL_SOURCE_SCRIPT_UNVERIFIED"`):

| Source ID | Clean Audio Path (`services/ai-engine/...`) | Linked Case Script | Specific Listening Check Needed |
|---|---|---|---|
| `B3-PUMP-01_clean` | `tests/transcription/fixtures/PUMP_011.mp3` | `CASE-PUMP-014` *(repo filename swap)* | Confirm exact spoken words against `CASE-PUMP-014` script |
| `B3-PUMP-02_clean` | `tests/transcription/fixtures/PUMP_014.mp3` | `CASE-PUMP-011` *(repo filename swap)* | Confirm whether speaker said `"discharge valve"` or `"discharge form"` |
| `B3-MOT-01_clean` | `tests/transcription/fixtures/MOT_005.m4a` | `CASE-MOT-005` | Confirm exact Hinglish words and phrasing |
| `B3-MOT-02_clean` | `tests/transcription/fixtures/MOT_006.aac` | `CASE-MOT-006` (partial) | Confirm exact spoken segment (`"re lubrication"` vs `"relubrication"`, `"driving"` vs `"drive-end"`) |
| `B3-MOT-03_clean` | `tests/transcription/fixtures/MOT_017.m4a` | `CASE-MOT-017` | Listen closely: Whisper produced `"covering the vibration"` and omitted `"bearing garam"` — confirm what speaker actually said vs what Whisper missed |
| `B3-COMP-01_clean` | `tests/transcription/fixtures/COMP_001.m4a` | `CASE-COMP-001` | Speaker starts with `"Haan,"` (absent from script); confirm full spoken phrasing |
| `B3-COMP-02_clean` | `tests/transcription/fixtures/COMP_003.wav` | `CASE-COMP-003` | Confirm exact spoken phrasing |
| `B3-COMP-03_clean` | `tests/transcription/fixtures/COMP_007.wav` | `CASE-COMP-007` | Confirm whether speaker said `"rattling"` or another word |
| `B3-COMP-04_clean` | `tests/transcription/fixtures/COMP_012.mp3` | `CASE-COMP-009` *(repo filename swap)* | Confirm exact spoken phrasing against `CASE-COMP-009` |

*(Optional spot-listen on noisy variants `data/b3_noisy_eval/audio/medium/*.wav` and `data/b3_noisy_eval/audio/high/*.wav` only when judging intelligibility or catastrophic Whisper failure severity. `B3-CAL-01` and `B3-CAL-02` already carry `REPO_HUMAN_VERIFIED_REF` from `Test01_ref.txt` / `Test02_ref.txt`.)*

---

## 3. Which Reference Transcripts Are Provisional

- All **`27` equipment rows** (`B3-PUMP-01..02`, `B3-MOT-01..03`, `B3-COMP-01..04` × `clean`, `medium`, `high`) carry `reference_status = "PROVISIONAL_SOURCE_SCRIPT_UNVERIFIED"`.
- These `reference_transcript` strings were populated from the linked `synthetic_cases.json` `symptom_text` scripts—not generated from Whisper predictions and not yet human-verified against the speaker's actual utterance.
- **Important rule:** Once you verify what was actually spoken on each of the `9` clean equipment clips, update `reference_transcript` for all `3` variants (`clean`, `medium`, `high`) of that `source_sample_id` identically, because the medium/high WAVs were synthesized from that exact clean recording.

---

## 4. Which Labels Need Verification

Review and verify all pre-populated triage columns in `ashi_b3_handoff.csv` / `ashi_b3_handoff.json`:
1. **`error_categories`** and **`observed_errors`**: Confirm or refine whether each Whisper mistake is a technical/equipment substitution (`Pump`→`Bump`/`Vam`, `coupling`→`covering`/`opening`/`company`, `compressor`→`compressive`/`Comprison`/`Comforce`, `axial vibration`→`Exil vibration`/`Accident regulation`), decoding repetition loop (`B3-MOT-02_high` `"paintis"` ×28, `B3-COMP-02_medium` `"gas"` loop, `B3-COMP-01_high` `"Ham test ke"` loop), severe truncation/hallucination (`B3-COMP-02_high`, `B3-COMP-04_high`, `B3-MOT-01_high`), or Hinglish spelling variant.
2. **`uncertain_words`**: Verify ambiguous/garbled tokens flagged for human confirmation.
3. **Downstream extraction / B1–B2 labels (Ashi's primary task):** Add your extraction / symptom-entity / error annotations against the noisy `whisper_prediction` text.
4. **Do not delete or "clean up" `whisper_prediction`:** Preserving authentic Whisper errors—even catastrophic loops and truncations—is an explicit B3 acceptance requirement.

---

## 5. How Hinglish Spelling Conventions Should Be Recorded

During B3 calibration (`B3-CAL-02_clean`), `4` of `6` counted word errors were harmless Roman-script spelling variants (`sirf`→`sirph`, `liye`→`lie`, `maine`→`mainne`, `achi`→`achchhi`). Similar pairs appear in equipment samples (`dheere`/`dhire`, `zyada`/`zyaada`, `awaaz`/`aavaaz`, `dheele`/`dhili`, `sukhi`/`sookhi`, `nahi`/`nahin`, `me`/`mein`).

Please record an explicit **Hinglish Normalization / Spelling Convention** list (either in a companion column/note or a small convention section returned with the verified file) specifying:
1. Canonical Roman-script spelling to use inside human-verified `reference_transcript` (e.g., always `nahin` vs `nahi`, `zyada` vs `zyaada`).
2. Whether benign transliteration pairs should be treated as equivalent during normalized WER/CER evaluation vs flagged as spelling variants.

---

## 6. How to Update `review_status` and `reference_status`

After completing review for each row:
- Update **`reference_status`** on the `27` equipment rows from `"PROVISIONAL_SOURCE_SCRIPT_UNVERIFIED"` to `"HUMAN_VERIFIED"` (leave the `6` calibration rows as `"REPO_HUMAN_VERIFIED_REF"` unless corrected).
- Update **`review_status`** from `"PENDING_ASHI_REVIEW"` to `"VERIFIED_BY_ASHI"` (or `"NEEDS_RE_RECORDING"` if any clip is unintelligible even in clean audio).

---

## 7. Expected Final Verified Output to Return

When done, please share back:
1. Updated **`ashi_b3_handoff.csv`** (and/or updated **`ashi_b3_handoff.json`** synced identically across all `33` rows) with:
   - human-verified `reference_transcript` + updated `reference_status`,
   - verified `error_categories`, `observed_errors`, `uncertain_words`,
   - updated `review_status`,
   - your extraction/entity labels (as additional columns or companion JSON keyed by `sample_id`).
2. Your brief **Hinglish spelling convention note** so corpus WER/CER can be run cleanly on the `27` equipment samples.

---

## Reference Documents
- `docs/sprint-3/B3_HANDOFF_TO_ASHI.md`
- `docs/sprint-3/B3_DATASET_DESIGN.md`
- `docs/sprint-3/B3_WHISPER_EXECUTION_REPORT.md`
