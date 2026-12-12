# Ashi Jain — Sprint 3 ZIP Deliverables Inspection & Integration Summary

**Target Branch:** `integration/ashi-zip-deliverables` (branched from `main` @ `a7b5a0f`)  
**Sources Inspected:**
- **ZIP 1:** `Operational_Sense_B7_Engineering_Package_v2.1.zip` (`804,695` bytes, SHA-256 `f5fb1b5dae2369ada8471200bad84342dcab2aa7a9514b1227aab65ff2a6e852`)
- **ZIP 2:** `B2_Dataset_Professional_Package_Draft_v0.1.zip` (`171,097` bytes, SHA-256 `2994a0a00aab2a6892fb984907ec39ea30dd2c6d05962827fafb2077adb6ff6c`)

---

## 1. Version Reconciliation & Conflict Resolution

1. **B2 Dataset Conflict (`v0.1-draft` vs. `v1.0-qa`):**
   - **ZIP 2** (`B2_Synthetic_Dataset/`, `2026-12-10`) is `0.1-draft` (`second_member_review: "PENDING"`), which contained `61` exact duplicate groups including `27` cross-split exact duplicate groups.
   - **ZIP 1** embeds **`B2_Dataset_Final_v1.0/` (`1.0-qa`, `2026-12-11`)** inside `B7_LoRA_Fine_Tuning_v2.0/data/B2_Dataset_Final_v1.0/`, and archives an exact byte-for-byte copy of ZIP 2 inside `source_archive/B2_Dataset_Professional_Package_Draft_v0.1.zip`.
   - `1.0-qa` resolves all cross-split duplicate leakage (`final_cross_split_group_leakage = 0`), preserves `240 / 30 / 30` splits, records first-pass label corrections (`review/correction_log.csv`), and adds automated schema/duplicate validation (`scripts/`, `tests/`).
   - **Resolution:** Integrated **`B2_Dataset_Final_v1.0` (`1.0-qa`)** at `services/ai-engine/b7_lora_fine_tuning/data/B2_Dataset_Final_v1.0/`. Did **not** overwrite it with ZIP 2 `0.1-draft`, and excluded the redundant nested `.zip` archive (`B2_Dataset_Professional_Package_Draft_v0.1.zip`) and duplicate PDFs/draft workbook copies from Git.
2. **Recovered Sprint 3 Reference Documents (`docs/sprint-3/`):**
   - `docs/sprint-3/B1_Annotation_Guide_v0.1.pdf` (`144,251` bytes, SHA-256 `2b8ca98b3cc2...`)
   - `docs/sprint-3/Sprint_3_AI_Team_Task_Plan.pdf` (`103,804` bytes, SHA-256 `35329413bba3...`)
   - `docs/sprint-3/B4_EVALUATION_PROCESS.md` (`5,987` bytes, SHA-256 `6f8f82aa4f07...`, matches `B4_Process_Log_Udit.md` in ZIP 1 and `B4_EVALUATION_PROCESS.md` from Udit's archive)
3. **Preserved Untouched:**
   - All Ujjwal (`A2`, `A4`, `B3`, `B5`), Udit (`B4` in `services/backend/src/modules/extraction/`), Ashi (`A3`, `A5` in `services/AI_Retrieval/`), backend (`services/backend/`), database (`database/`), and web (`apps/web/`) files on `main`.
4. **Known Internal Discrepancies Preserved Faithfully:**
   - `services/ai-engine/b7_lora_fine_tuning/logs/local_qa_test_results.txt` and `evaluation/RESULTS_STATUS.md` state `10` B7 unit tests, whereas `tests/test_b7_release.py`, `logs/unit_test_results.txt`, and `logs/B7_execution_status.json` contain/report `12` tests (all `12` pass).
   - `README.md` / `logs/decision_register.md` / `logs/B7_execution_status.json` record Track B as owner-confirmed approved (`2026-12-11`), whereas `evaluation/RESULTS_STATUS.md` still lists Track B approval as pending.

---

## 2. Deliverable & Verification Status

- **A3 (Relaxed Lane):** Already on `main` (`779b463` / PR `#73`); no updates in either ZIP. Unit tests pass (`15 passed`), **not wired** into `search.py`, `repository.py`, `services/backend/`, or `apps/web/`.
- **A5 (AI-Side Revocation Audit):** Already on `main` (`779b463` / PR `#73`); no remediation code in either ZIP. `test_gap_soft_deleted_case_excluded_in_sql` and `test_gap_wrong_tenant_isolated_in_inmemory_repository` still fail (`77 passed, 2 failed` in targeted retrieval suite), and `case.repository.ts` still does not sync `historical_case`.
- **B2 (`v1.0-qa`):** Integrated (`services/ai-engine/b7_lora_fine_tuning/data/B2_Dataset_Final_v1.0/`). `validate_dataset.py` (`240/30/30`), `detect_duplicates.py` (`0` cross-split leakage), and `tests/` (`7 passed`) all pass. **Independent second-member review remains `NOT_STARTED` and team decisions remain `NOT_CONFIRMED_BY_TEAM`.**
- **B3 (ASR Human Review):** No updates in either ZIP (`33/33` clips remain `PENDING_ASHI_REVIEW`).
- **B7 (LoRA Fine-Tuning `v2.1`):** Integrated (`services/ai-engine/b7_lora_fine_tuning/`). `test_b7_release.py` (`12 passed`), `compileall` (pass), `dataset_audit.audit()` (matches `dataset_quality_report.json`), and notebook JSON (`16` cells) verified. **Experiment NOT executed** (no CUDA GPU, no `transformers`/`peft`/`accelerate`/`bitsandbytes`/`google-genai`, no adapter weights, no training log, no live Gemini run, and no B7-to-B4 JS scoring adapter).
