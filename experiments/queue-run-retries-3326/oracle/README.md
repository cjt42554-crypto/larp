# Preserve the prefix across rejected Run cuts

`prefix_end` is the end of the materialized prefix. The deferred planner leaves it in place when the suffix contains `Step::Run`. The rejected candidate still consumes one attempt. At the first Run-free candidate `j`, the planner merges the complete range `[prefix_end, j)`, including the list that contained the Run. The prefix holds summary data, so deferring its construction has no execution side effects.

The envelope also remains safe when these builds are deferred. The current suffix is a subset of each earlier suffix. Rebuilding the missing prefix against the smaller envelope retains every read that can intersect a current suffix write. The oracle checks those current queries instead of requiring identical stored read buffers.

The pinned production source has one `is_cut_safe` caller, `plan_bounds`. The two direct calls in existing unit tests both pass Run-free suffixes. Moving the Run check out of the helper avoids scanning the same suffix twice on a candidate that proceeds to prefix construction. The helper's Run-free precondition is explicit in the patch.

## Production regression

The test-only patch calls the private production `plan_bounds`. The candidate indices are 4, 5, 6, and 7. A Run on list 6 rejects the first three candidates. The fourth succeeds with independent reads. Adding a conflict to list 0, the skipped list 5, or the Run's list 6 makes the fourth candidate reject. The same patch applies to the parent, the envelope change, the defer change, and their combination. [Test-only patch](three-run-retries-test.patch)

## Observed oracle coverage

The harness applies the two scoped patches to parent `80f1aad68e17f09d46f2bdb71d6b377487f1c9d1`. The three patched implementations match the source identities of the HostList timing experiment before the test overlay. All 50 native tests pass. Arithmetic overflow checks are enabled. [Source identities](reference/identities.tsv) · [Test totals](reference/checks.tsv)

| Arm | Boundary vectors | Candidate decisions | Skipped prefix builds | Suffix write queries compared |
| --- | ---: | ---: | ---: | ---: |
| Parent | 4,096 | 14,217 | 0 | 348,270 |
| Envelope | 4,096 | 14,217 | 0 | 348,270 |
| Deferred prefix | 4,096 | 14,217 | 3,954 | 227,048 |
| Combined | 4,096 | 14,217 | 3,954 | 227,048 |

All four return the same boundaries. Each decision matches the independent raw-interval oracle, including decisions that skip prefix construction. At every skip, the recorded frontier and prefix fields retain their last materialized values. At a materialized candidate, the harness checks the recovered slice, writer ranges, owner ranges, non-carded identities, and each suffix write query. The bitmap oracle adds 2,560 prefix checkpoints across 512 input cases. [Coverage](reference/coverage.tsv)

Each deferred arm rejects four deliberate mutations. Advancing the frontier on a skip loses earlier reads. Omitting the final recovered list loses a conflict in the Run's list. Stopping at the first Run loses the fourth candidate. Failing to count a Run rejection allows a fifth candidate. [Mutation results](reference/mutations.tsv)

## Reproduce

Use a local Git repository containing the pinned parent, Python 3, `patch`, and Rust with Edition 2024 and let chains. The script reads the pinned source with `git show`, builds a temporary test program, and emits the four TSV tables. On Linux, `--cpu` optionally pins the run with `taskset`.

```sh
python3 verify.py ./larp results
```
