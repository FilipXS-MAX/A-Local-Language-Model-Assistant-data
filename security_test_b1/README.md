# Test B1 – integration and security test matrix (data for Table 11)

Scripted test of the authentication, authorization and write-validation mechanisms of the SmartAI Line platform,
executed once against the running system (all containers, physical PLC connected) on 2026-12-07,
20:51:34–20:51:54 UTC. **Result: 79 of 79 test cases produced the expected outcome.**

## Procedure

- The test client called the REST API (`/api/v1`) and the STOMP WebSocket endpoint (`/ws-values`) of the backend
  directly, using the four role accounts of the laboratory installation (WORKER, OPERATOR, ADMIN, SUPER_ADMIN).
- Expected outcomes are those required by the design: the minimum role of every endpoint is taken from its
  authorization annotation in the backend; denied requests must return HTTP 403, unauthenticated or invalid
  tokens 401/403, invalid write requests HTTP 4xx without any write to the PLC.
- The test was non-destructive: the AI operator was switched off and the line was idle; no request moved an
  actuator (rejected writes only, plus one write of the value the variable already had, verified by reading the
  PLC state before and after). A temporary user account was created and soft-deleted again by the test.
- Chat requests that ask the assistant to control the line were sent with the highest role (SUPER_ADMIN); the PLC
  outputs were read before and after every request.

## Results by group

| Group | Test cases | Passed |
|---|---|---|
| Authentication (login of the 4 roles, wrong password, unknown user, missing / malformed / altered / unsigned / expired token) | 11 | 11 |
| Tokens (refresh rotation, reuse of a rotated refresh token, refresh after logout) | 3 | 3 |
| Role matrix (10 endpoints × 4 roles) | 40 | 40 |
| PLC write validation (unknown or read-only variable, missing name, non-boolean value, malformed body, write by a WORKER, valid write by an OPERATOR) | 7 | 7 |
| Chat assistant is read-only (4 control requests in SK/EN/DE, PLC outputs unchanged) | 4 | 4 |
| User management (creation by a non-admin, creation / login / soft deletion of a temporary account, login of the deleted account) | 5 | 5 |
| Password policy (weak new password, wrong current password) | 2 | 2 |
| Audit log (entries for login, logout, user creation, user deletion) | 4 | 4 |
| WebSocket (STOMP CONNECT without token, with malformed token, with valid token) | 3 | 3 |
| **Total** | **79** | **79** |

## Files

| File | Content |
|---|---|
| `b1_test_matrix.csv` | all 79 test cases: id, group, test, expected outcome, observed outcome (HTTP status / STOMP frame), pass |
| `b1_role_matrix.csv` | role matrix: endpoint × role → observed HTTP status |
| `results.json` | the same data with run times and the SHA-256 of the test script |
| `stats.json` | summary by group |
| `RESULTS.md` | human-readable table of all test cases |

Not part of this test: recovery after a PLC cable disconnection or a backend restart (physical procedure).
Passwords and tokens are not stored in any file; the script reads the password from the environment variable
`B1_PASSWORD`.
