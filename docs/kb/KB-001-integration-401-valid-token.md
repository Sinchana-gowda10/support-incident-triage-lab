# KB-001 - "Our integration gets Access Denied (401) even with a valid token"

**Applies to:** MobilityTrack API integrations (HR systems, booking feeds). **Related incident:** INC-001.

## Symptom
Your system receives `401 Unauthorized` with error code `AUTH_INVALID_SCHEME`, although the token
was just issued and works in Postman or the web page.

## Cause in plain language
The word in front of the token (`Bearer`) should be accepted in any upper/lower case. A release
briefly accepted only `Bearer` with a capital B, so systems sending `bearer` were turned away.
This was fixed on our side; no change is needed in your system.

## Resolution
* Fixed permanently by CHG-001. Retry the failed calls; they will succeed.
* Temporary workaround if ever needed: send `Authorization: Bearer <token>` (capital B).

## Tier 1: resolve or route at first contact
1. Ask for the error code in the response body (or the `x-request-id` header).
2. `AUTH_EXPIRED` -> client must request a new token (tokens last 60 minutes). Resolve.
3. `AUTH_INVALID_CLIENT` -> credentials wrong; verify client ID, never ask for the secret in a ticket.
4. `AUTH_INVALID_SCHEME` and they send `bearer ...` -> route to Tier 1.5 as **P2** with the request id
   (runbook RB-api-401-triage).
