# Sprint 3 lifecycle API handoff

The Express routes call ReviewService with the authenticated tenant, actor and role. Submit, verify, reject and revoke each lock the parent case and record the transition and audit event in one PostgreSQL transaction. Review detail supplies case-bound evidence references and the actions available to the caller. Field execution approval is a separate Domain 4/5 dependency.

Use the [implemented API contract](api-contracts/Sprint_3_API_Contract.md) for routes, role restrictions, request fields and status codes. The [backend implementation report](../sprint-3/SPRINT_3_BACKEND_IMPLEMENTATION.md) explains the persistence mapping and the constraints on legacy approvals.
