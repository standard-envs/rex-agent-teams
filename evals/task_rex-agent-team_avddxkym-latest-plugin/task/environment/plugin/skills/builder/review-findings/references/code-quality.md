# Code quality notes for review rounds

Our own words, drawn from common review and test-review practice.

## Is the finding valid?

- Name the input, the state and the wrong result: that reproduces the finding, and the three questions
  in step 2 of `SKILL.md` decide whether it is fixed. If you cannot name them, the finding is a
  question: answer it on the thread.
- Read the code the finding points at as it is at your head, not as the bot quoted it; bots review
  stale lines.
- A finding about behavior the spec asked for is a question for the orchestrator, not a fix.

## Worth versus validity

A style preference, a rename across untouched files or a speculative edge the spec rules out is not
valid under step 2: say so in one line and close it. A valid finding is always fixed here.

## Fix the cause

- Before patching, ask what produced the defect. If the same cause could produce it elsewhere, fix
  the cause and every place it shows.
- A second finding of one class means the design is wrong: stop and ask for a redesign ruling.
- No fallback, retry, cap or timer the spec does not name, to make a finding go away.

## Negative cases

For every fix, a test that fails before it: the bad input, the empty case, the boundary, the
concurrent or repeated call. A fix with no failing-first test is not shown to fix anything.

## Test smells

- A test that asserts what the code does by restating it (a mock returning X, then asserting X).
- A test pinned to text (SQL, HTML, log lines) instead of behavior.
- A test that passes with the change reverted: revert it and see.
- A fixture the real system would reject.
- A test that sleeps or depends on order or wall-clock time.
- Mock-database semantics, exact mock transport-payload or call-ledger checks, and synthetic
  malformed-state or exception parameter sweeps belong in offline scratch proof if needed, not committed
  PR tests.
