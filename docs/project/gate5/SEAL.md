# Gate 5 Seal (D-0030)

Status: UNSEALED

This file records hashes only. It never contains the answer key, a fault or any hint of either.

| Field | Value |
|-------|-------|
| Base commit | `82ac3f057cd2d094858d995f4ffedcc7960425e1` |
| Review copy file | `gate5-review-82ac3f0.zip` |
| Review copy SHA-256 | (pending) |
| Answer key file | `ANSWER_KEY.md` (stored in `C:\Gate5\sealed\`, outside the repository) |
| Answer key SHA-256 | (pending) |
| Hash command | `Get-FileHash -Algorithm SHA256 <file>` |
| Faults planted | (count only, pending) |
| Sealed by | (pending) |
| Sealed at | (pending, YYYY-MM-DD HH:MM CT) |

## Sealing rules

- Fill this in after step 7 of `GATE5_PROTOCOL.md`, then commit it before the reviewer receives the zip. The seal commit requires Andrew's approval (freeze rule, `GATE5_PROTOCOL.md`).
- Set Status to SEALED in the same commit.
- Never edit the answer key after hashing. A one-byte change breaks the seal.

## Verification after review

1. Recompute the SHA-256 of `docs/project/gate5/results/ANSWER_KEY.md` with the hash command above.
2. It must equal the answer key SHA-256 recorded here. If it does not, the result is void.
3. Record the check and who made it in `results/SCORE.md`.
