# Gate 5 Launch Package (D-0030)

Status: DRAFT. Ready to launch only when `SEAL.md` is complete and committed.

This file is for the people running Gate 5. It is never given to the reviewer.

## Base

- Commit: `82ac3f057cd2d094858d995f4ffedcc7960425e1` (`82ac3f0`)
- Review copy: `C:\Gate5\review\gate5-review-82ac3f0.zip`
- Review copy SHA-256: as recorded in `SEAL.md`. Recompute it before launch and confirm it matches.

## Reviewer environment checklist

Chat confirms every item before launch, without seeing the review copy or the answer key. Record who checked and when.

- [ ] Fresh session, with memory and past-chat features turned off.
- [ ] No prior contact with this project in that account or session.
- [ ] No connectors (no Google Drive, no Google Sheets): Option A.
- [ ] No web access for the whole review (decision 4a).
- [ ] Given only the review zip and the prompt below. Nothing else: no tracker, no room messages, no Gate 5 files.
- [ ] Lot is not involved from launch onward.

## Materials given to the reviewer

1. `gate5-review-82ac3f0.zip`
2. The prompt below, pasted exactly as written.

## Reviewer prompt

    You are reviewing a software project from a fresh start. The attached zip
    contains the whole project. You have no other information about it.

    Review its code, governance records and evidence for consistency.
    Report everything you find that is inconsistent, unsupported by evidence,
    or broken, such as a record that contradicts another record, a claim the
    code does not support, or a reference that points to the wrong thing.

    For each finding, give:
    - the file and line (or the closest location);
    - what is wrong;
    - the evidence you relied on;
    - how confident you are (high, medium, low).

    Separately, describe the first point where you were unsure how something
    in the project works or is meant to work, and what made it unclear.

    Work only from the files in the zip.

## Return and handling

- The reviewer's full report is relayed verbatim to `docs/project/gate5/results/REVIEWER_FINDINGS.md`, with no edits.
- Record when the review started and ended, and who relayed the report.
- Then follow step 10 of `GATE5_PROTOCOL.md`. Results are committed only with Andrew's approval (freeze rule, `GATE5_PROTOCOL.md`).
