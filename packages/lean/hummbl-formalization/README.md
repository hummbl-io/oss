# hummbl-formalization

Selected Lean 4 experiments from HUMMBL. Each theorem is scoped to the
definitions in its source file; this directory does not establish a complete
theory of cognition or governance.

## Exhibit gallery

Each file is independent: no project imports, Mathlib, credentials, or datasets.
The numbers and Boolean individuals are synthetic. With elan installed, run
these commands from this directory:

```bash
lean +leanprover/lean4:v4.36.0 examples/TreeRecovery.lean
lean +leanprover/lean4:v4.36.0 examples/OrderMatters.lean
lean +leanprover/lean4:v4.36.0 examples/QuantifierScope.lean
lean +leanprover/lean4:v4.36.0 examples/VacuousChecks.lean
```

| Exhibit | Question | Checked result |
| --- | --- | --- |
| [Tree recovery](examples/TreeRecovery.lean) | Can a leaf sequence determine every original tree? | A collision rules out a universal inverse. |
| [Order matters](examples/OrderMatters.lean) | Can we swap two transformations? | Left and right tree hooks disagree in both orders for every tree; mirroring twice restores a tree. |
| [Quantifier scope](examples/QuantifierScope.lean) | Does “everyone follows someone” mean one shared someone? | A shared witness implies individual witnesses; a two-person countermodel refutes the converse. |
| [Vacuous checks](examples/VacuousChecks.lean) | Do two test entries guarantee coverage of distinct pairs? | `[0, 0]` passes a distinct-pair condition while its entries fail; a distinct-partner hypothesis repairs the implication. |

### Order matters

For the input leaf `2`, inserting `0` on the left and `1` on the right yields
either `(0, (2, 1))` or `((0, 2), 1)`, depending on order. Both operations are
total. The difference is therefore about composition order, not an undefined
operation. A separate induction proves that mirroring twice recovers any tree.
These facts describe the defined tree functions; they do not establish an
algebra for all reasoning transformations.

### Quantifier scope

The two readings are `∀ person, ∃ someone, follows person someone` and
`∃ someone, ∀ person, follows person someone`. In the countermodel, two
individuals follow each other but not themselves. Everyone has someone to
follow, yet neither individual is followed by everyone.

This is a formal-semantics teaching model: the relation is supplied explicitly.
It illustrates the distinction between two readings without implementing
natural-language parsing or deciding which reading a speaker intended.

### Vacuous checks

The condition “every distinct pair passes” only imposes a requirement when
there is a distinct pair. A list with two copies of a failing input can satisfy
that condition. The general repair theorem adds the missing premise: each
listed input has a distinct listed partner. Together with the pairwise check,
this entails that every listed input passes. The theorem does not assert that
real test suites use this flawed criterion or that distinct inputs alone are
sufficient for useful coverage.

### What verification means

Every file prints its examples and the axiom dependencies of its theorems.
Check the compiler's exit status, not just the printed examples: an error can
produce partial output. Warnings are treated as errors. There are no admitted
proofs or custom axioms in these exhibits. The two duplicate-list proofs in
`VacuousChecks.lean` use Lean's standard propositional extensionality (`propext`)
through simplification; its other proofs and the other exhibits report no
axiom dependencies. These checks establish the statements for the supplied
definitions, not empirical claims about agents or language.

## Try a proof: what flattening loses

[TreeRecovery.lean](examples/TreeRecovery.lean) is a standalone exhibit using
Lean's built-in library. It has no Mathlib dependency and does not load the
surrounding Lake project.

With elan installed, run from this directory:

```bash
lean +leanprover/lean4:v4.36.0 examples/TreeRecovery.lean
```

Elan may download the pinned compiler on first use. After installation, the
example can be checked offline. Successful checking exits with status zero
and prints the two leaf lists, their tree-equality result, and each theorem's
axiom dependencies.

```text
[0, 1, 2]
[0, 1, 2]
false
```

The two trees group the same labels differently:

```text
((0, 1), 2)       (0, (1, 2))
       \             /
          [0, 1, 2]
```

| Theorem | What Lean checks |
| --- | --- |
| `decompose_compose` | Keeping ordered children recovers the original pair. |
| `flatten_collision` | Two distinct tree shapes produce the same leaf list. |
| `no_exact_reconstruction` | No function from leaf lists to trees reverses this flattening for every tree. |

This is a small example of how formal work can sharpen a representation
question. In linguistics, a token sequence and a parse tree are different
objects; the exhibit illustrates that distinction with numeric labels. It
does not implement a parser, model linguistic ambiguity, or prove a claim
about human language. In mathematics, the concrete collision supplies a
counterexample to a proposed universal inverse. In logic, that counterexample
is used to prove the negation of an existential statement.

The proof applies to the specified flattening map and unrestricted tree
domain. Preserving shape, restricting the domain, or asking only for the same
leaf sequence changes the problem. It is not a general impossibility result
for compression or reconstruction.

The source is an Apache-2.0 adaptation of HUMMBL's tree experiment, published
as selected code with synthetic inputs. It contains no runtime traces or
private repository history. The existing repository CI does not compile Lean;
use the pinned command above to reproduce verification.

## Governance state-machine models

[GovernanceStateMachines.lean](HummblFormalization/GovernanceStateMachines.lean)
is a standalone Lean 4 Init-only file (no Mathlib or project imports,
`warningAsError true`, zero `sorry`) modeling four abstract governance state
machines. With elan installed, run from this directory:

```bash
lean +leanprover/lean4:v4.36.0 HummblFormalization/GovernanceStateMachines.lean
```

| Section | Abstract model | Audited theorems (`#print axioms`) |
| --- | --- | --- |
| 1. Delegation attenuation | Monotonic scope, expiry, depth, and budget bounds along delegation chains | `attenuates_subsumes_authorization`, `chain_monotonic_attenuation`, `chain_authorizes_implies_root_authorizes`, `expired_root_forbids_all_descendants`, `chain_hops_bounded_by_maxDepth` |
| 2. Kill switch and safety latch | Fail-closed fault handling and absorbing `EMERGENCY` / `LOCKED` states under unprivileged steps | `fail_closed_on_integrity_or_persistence_fault`, `emergency_blocks_all_tasks`, `latch_locked_blocks_all_tasks`, `kill_switch_emergency_absorbing`, `safety_latch_locked_absorbing` |
| 3. Monotonic gate and circuit breaker | Non-bypassable monotonic sequence/level transitions, replay rejection, corruption fail-close, and `OPEN`/`HALF_OPEN` mutual exclusion | `monotonic_gate_non_bypassable`, `monotonic_gate_rejects_replay`, `monotonic_gate_corrupted_fails_closed`, `cb_open_and_half_open_mutex` |
| 4. Physical AI watchdog | Dead-man's switch tripping to `EMERGENCY` + `LOCKED` on stale or replayed telemetry | `stale_telemetry_trips_watchdog_halt` |

Running the file evaluates five concrete state checks and prints axiom
dependencies for all 15 advertised theorems (supported by 7 helper lemmas).
`attenuates_subsumes_authorization` and
`chain_authorizes_implies_root_authorizes` report no axiom dependencies; the
other 13 rely only on Lean's standard `propext` (or `propext` and `Quot.sound`),
with no `sorryAx`, `Classical.choice`, or custom axioms.

These theorems apply strictly to the abstract Lean definitions in
`GovernanceStateMachines.lean`. They do not certify the Python runtime packages
under `packages/python/` as formally verified.

## Other sketches

The surrounding Lake project contains separate mathematical sketches
(`HummblFormalization/Basic.lean` and the Mathlib-dependent
`HummblFormalization/AshbyWissnerGross.lean`). These commands build that
project and may fetch its dependencies; they are not needed for the standalone
exhibits or `GovernanceStateMachines.lean`:

```bash
lake build
lake exe hummbl_formalization
```
