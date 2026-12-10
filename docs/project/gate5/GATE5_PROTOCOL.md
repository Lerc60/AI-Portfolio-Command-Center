# Gate 5 Protocol (D-0030)

Status: DRAFT (experimental). Approved by Andrew "as a working draft for D-0030 execution", as reported by Lot on 2026-12-09 23:48 CT. Confirmed: decided by Andrew, relayed by Lot 2026-12-10. Evaluated after Gate 5 before any permanent adoption.

This file describes the method only. It contains no fault details, and none may be added to it.

## Purpose

Test whether a cold reviewer, given only the project at a fixed commit, finds planted inconsistencies using the project's own records, evidence and checks, and record where the reviewer first becomes unsure how something works (first point of confusion).

## Roles

| Role | Who | Responsibility |
|------|-----|----------------|
| Approval authority | Andrew | Approves the protocol, the launch and the final result. |
| Fault designer | Lot | Designs the faults and writes the answer key. Takes no part in the review once it starts. |
| Executor | Andrew | Builds the review copy, plants the faults, normalizes, packages and seals. |
| Reviewer | Cold reviewer | Reviews only the review copy, with the launch prompt. Stays blind to this protocol, the seal and the answer key. |
| Scorer | Lot | Compares findings with the answer key after the review ends. |
| Score verifier | Chat | Checks the seal and the scoring independently. Must not be the executor. Decided by Andrew, relayed by Lot 2026-12-10. |
| Reviewer experience | Chat | Checks the reviewer environment (LAUNCH_PACKAGE.md checklist) before launch, without seeing the review copy or the answer key. Owns the First Point of Confusion analysis (D-0030 step 6) after the reveal. Assigned by Lot, 2026-12-10 00:15 CT; exact scope to be confirmed. |
| Non-blind preparation | Claude | Writes these three documents. Never sees the review copy or the answer key before results are published. |

## Locations

In the repository (no confidential content):

- `docs/project/gate5/GATE5_PROTOCOL.md`: this method.
- `docs/project/gate5/LAUNCH_PACKAGE.md`: reviewer environment, materials and prompt.
- `docs/project/gate5/SEAL.md`: hashes only.
- `docs/project/gate5/results/`: created after the review ends.

Outside the repository, on Andrew's PC, never connected to any agent session:

- `C:\Gate5\review\`: the review copy and its zip.
- `C:\Gate5\sealed\`: `ANSWER_KEY.md`.

The answer key is never placed in Git, GitHub, OneDrive, Google Drive, the tracker or the room before the reveal.

## Base

The review copy is built from commit `82ac3f057cd2d094858d995f4ffedcc7960425e1` (`82ac3f0`, v0.1.3 sign-off). That commit predates `docs/project/gate5/`, so the review copy contains neither this protocol nor the seal.

## Freeze rule

Freeze rule (D-0030): from the v0.1.3 sign-off commit `82ac3f0` until Gate 5 results are recorded, nothing lands on main except (1) docs/project/PLAN.md and (2) files under docs/project/gate5/. Every such commit requires Andrew's approval before it is made. Sources: Andrew, 2026-12-10 00:00 CT: "Treat this as a docs-only exception during the freeze." ANDREW-002 reserves to Andrew: "Anything related to Gate 5."

## Authority

- ANDREW-002 (2026-12-09 21:42 CT) reserves to Andrew: "Anything related to Gate 5." Every Gate 5 commit (these documents, the seal and the results) therefore requires Andrew's approval before it is made.
- Andrew, 2026-12-09 23:57 CT: "4a: No web access during review." "4b: Lot designs the fault and answer key. Andrew executes the fault injection and sealing steps. Reviewers remain blind."

## Procedure

All commands run in PowerShell. Steps 1 to 8 are done by the executor.

1. Export the committed tree, with no history and no ignored files. Run from `C:\Projects\AI-Portfolio-Command-Center`:

       git archive --format=zip -o C:\Gate5\review\base-82ac3f0.zip 82ac3f0
       Expand-Archive C:\Gate5\review\base-82ac3f0.zip -DestinationPath C:\Gate5\review\work

   Never copy the working folder: a copy that includes `.git` exposes every planted change through `git status` or `git diff`.

2. Plant the faults in `C:\Gate5\review\work` exactly as the answer key describes. Nowhere else.

3. Preserve LF line endings. The base is LF throughout, so no text file may contain a carriage return. This must list nothing:

       Get-ChildItem C:\Gate5\review\work -Recurse -File -Exclude *.png |
         Where-Object { [IO.File]::ReadAllText($_.FullName).Contains("`r") } |
         Select-Object FullName

4. Normalize timestamps, so edited files do not stand out:

       Get-ChildItem C:\Gate5\review\work -Recurse |
         ForEach-Object { $_.LastWriteTime = '2026-12-09 12:00:00' }

5. Package:

       Compress-Archive -Path C:\Gate5\review\work\* -DestinationPath C:\Gate5\review\gate5-review-82ac3f0.zip

6. Write `C:\Gate5\sealed\ANSWER_KEY.md` from Lot's design, saved as UTF-8 with LF line endings and no BOM. One entry per fault, with:
   - fault ID;
   - file and line;
   - original text and planted text;
   - category;
   - expected detection: a named automated check, or human review only;
   - what counts as found.

   The scoring rules go in the same file. Do not edit the key after step 7.

7. Hash both files with this exact command:

       Get-FileHash -Algorithm SHA256 C:\Gate5\review\gate5-review-82ac3f0.zip
       Get-FileHash -Algorithm SHA256 C:\Gate5\sealed\ANSWER_KEY.md

8. Fill in `SEAL.md` with the hashes, the fault count and the sealing time. Commit it, with Andrew's approval and an independent verifier. Only then give the zip to the reviewer.

9. The review runs as `LAUNCH_PACKAGE.md` describes. The reviewer's report is relayed verbatim, with no edits and no commentary.

10. After the review ends:
    - copy the report to `results/REVIEWER_FINDINGS.md`;
    - copy the answer key to `results/ANSWER_KEY.md`;
    - recompute the key's SHA-256 and confirm it matches `SEAL.md`;
    - the scorer writes `results/SCORE.md`;
    - the score verifier checks the hash match and the scoring;
    - Chat writes the First Point of Confusion analysis from `results/REVIEWER_FINDINGS.md`;
    - the results are committed only with Andrew's approval.

## Scoring

The answer key fixes the scoring rules before sealing. At minimum, the score records:
- each fault: found, partly found or missed;
- findings that match no planted fault, kept separately, because they may be real issues;
- the reviewer's first point of confusion.

## Confidentiality

- Only Lot and Andrew know the key's contents before the reveal. Chat, Perc, Gem and Claude do not see the key or the review copy before the reveal.
- `C:\Gate5` is never connected to any agent session.
- The reviewer has no connectors and no web access. The repository is public on GitHub and would show this protocol.
- The reviewer must be cold: a fresh session with memory and past-chat features off, and no prior contact with this project.
- Lot does not take part once the review starts.
- Breach rule: if the key, a fault or any hint of either appears in a shared place, stop. Design new faults and re-seal. A compromised key is never used.

## Change control

Changes to this protocol before the review need Andrew's approval, and a new seal if any sealed input changes. Commits follow the freeze rule above. After the review, the protocol is evaluated before any permanent adoption.
