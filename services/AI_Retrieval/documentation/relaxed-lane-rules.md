# Relaxed Lane Rules

## 1. Activation
The relaxed lane is enabled only when fewer than three strict results are available.

## 2. Eligibility
- Results must belong to the same tenant.
- Only VERIFIED and non-revoked cases are eligible.
- Results must belong to the same equipment class. This class restriction must be enforced by the retrieval query or its caller.

## 3. Subsystem Matching
Results with a different or missing subsystem may be considered in the relaxed lane.

## 4. Result Classification
- Relaxed results are informational only.
- Relaxed results must never be counted as strict results.
- If equipment information is missing, results are for background reading only and the UI must receive a warning flag.

## 5. Warning Conditions
A warning is required for:
- Missing equipment information.
- Missing subsystem information.
- Weak relevance.
- Model mismatch.
- Missing model information.

No new relevance threshold is introduced by this decision logic.

## 6. Safety and Authorization
The relaxed lane must not bypass safety classification or Tier 3 authorization. Existing safety and authorization checks must remain enforced by the retrieval and API flow.

## 7. Integration Note
The decision function handles lane activation and warning flags. Equipment-class filtering, safety classification, Tier 3 authorization, and UI warning display must be enforced by the relevant integration layers.