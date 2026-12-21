# Kibar v0.1.0 · Windows UIA comparison · 21 Dec 2026

Two repeats per condition on one Windows system. Same WinForms fixture design, fresh test windows per run. The planned selection was A. In changed trials the harness scheduled B about 40 ms after the decision. Direct dispatch began immediately, before the change. Kibar waited for an input gap (120 ms setting), then a caller-supplied check read the actual selection and revision. Both paths used the same background cua-driver 0.52.0 callback when dispatched.

| Trial (on = guarded) | Selection at Click | Total action ms | Dispatch start ms after decision |
|---|---|---:|---:|
| fixed-1-on | SelA | 460.0 | 150.3 |
| fixed-2-off | SelA | 390.6 | 0.1 |
| fixed-3-off | SelA | 313.7 | 0.1 |
| fixed-4-on | SelA | 459.7 | 142.3 |
| changed-1-on | blocked | 138.8 | — |
| changed-2-off | SelB | 318.8 | 0.5 |
| changed-3-off | SelB | 338.1 | 0.5 |
| changed-4-on | blocked | 156.2 | — |

The direct path acted on B twice. The guarded path detected both mismatches and never called the driver in those trials. With stable A, all four actions reached A. The six sent calls returned effect=unverifiable; WinForms Click events established delivery. No sampled focus or cursor change or control-form click was observed.

This compares the entire wait-and-recheck pattern with direct dispatch, not the isolated effect of waiting or validation. It is not atomic. A change after revalidation can still race delivery. No physical drag, browser, foreground fallback, or coordinate clicks were tested. These are synthetic selections, not an estimate of real-world error rates.
## How to repeat the comparison

1. Use a disposable WinForms window with a list (A, B) and an action button. Log the selection and revision inside its Click handler. Start on A and capture the intended selection and revision.
2. Test both a stable selection and a scheduled change to B. For each, run guarded, direct, direct, guarded, resetting the fixture each time. Use the same background UI Automation button invocation, without foreground fallback.
3. For guarded trials, supply `guarded_click` with a live comparison of the list selection and revision, a final target check, and the same dispatch callback. Record whether validation ran and why a click was skipped.
4. Count events in the target, not just driver exit codes. Compare a second untouched form and sample focus and cursor position before and after. Brief changes during dispatch may go unobserved.

The table records a local experiment, not an automated CI test. The [terminal demo](../tools/demo_guarded_click.py) is a separate simulation.
