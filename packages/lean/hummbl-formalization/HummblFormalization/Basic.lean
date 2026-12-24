/-
SPDX-License-Identifier: MIT OR Apache-2.0
Copyright 2024-2026 Reuben Bowlby

# McShea's Persistence + Plasticity → Goal-Retaining Convergence

Self-contained Lean 4 (Init-only, zero Mathlib, zero sorry, warningAsError).
Replaces the earlier tautological definitions where `Persistent` was unused and
`SelfConverges` duplicated `GoalDirected`. Here:
  - `PersistentFrom target t₀ n traj` captures retention at `target` for every
    step `t` with `t₀ ≤ t < n` once reached.
  - `Plastic target starts run n` requires at least two distinct starts and
    convergence to `target` before horizon `n` for every distinct pair.
  - `GoalRetaining target starts run n` asserts BOTH reaching the target before
    horizon `n` AND remaining at the target at the terminal step `n - 1`
    (requiring BOTH plasticity AND persistence genuinely in the proof).
-/

set_option warningAsError true

namespace HummblFormalization.McShea

/-- A system state is an abstract value. -/
abbrev State := String

/-- A time index. -/
abbrev Time := Nat

/-- A system trajectory maps times to states. -/
def Trajectory := Time → State

/-- The target/attractor state of a system. -/
structure Target where
  state : State
  deriving DecidableEq, Repr

/-- A starting configuration is an initial state. -/
structure StartConfig where
  state : State
  deriving DecidableEq, Repr

/-- Persistence from step `t₀` through horizon `n`: once the trajectory is at
    `target.state` at step `t₀`, it remains at `target.state` for all `t` in `[t₀, n)`. -/
def PersistentFrom (target : Target) (traj : Trajectory) (t₀ n : Nat) : Prop :=
  traj t₀ = target.state → ∀ t : Nat, t₀ ≤ t → t < n → traj t = target.state

/-- Uniform persistence across all trajectories in a start set: whenever any
    trajectory hits `target.state` before `n`, it stays there through `n`. -/
def UniformlyPersistent (target : Target) (starts : List StartConfig)
    (run : StartConfig → Trajectory) (n : Nat) : Prop :=
  ∀ s ∈ starts, ∀ t₀ < n, PersistentFrom target (run s) t₀ n

/-- Plasticity: there exist at least two distinct starts, and every distinct pair
    converges to `target.state` within horizon `n`. -/
def Plastic (target : Target)
    (starts : List StartConfig)
    (run : StartConfig → Trajectory)
    (n : Nat) : Prop :=
  (∃ a ∈ starts, ∃ b ∈ starts, a ≠ b) ∧
  ∀ s₁ ∈ starts, ∀ s₂ ∈ starts, s₁ ≠ s₂ →
    ∃ t₁ < n, ∃ t₂ < n,
      (run s₁) t₁ = target.state ∧ (run s₂) t₂ = target.state

/-- Goal-directedness (reachability): every start reaches the target before `n`. -/
def GoalDirected (target : Target)
    (starts : List StartConfig)
    (run : StartConfig → Trajectory)
    (n : Nat) : Prop :=
  ∀ s ∈ starts, ∃ t < n, (run s) t = target.state

/-- Goal-retaining convergence: every start reaches `target.state` before `n`
    AND remains at `target.state` at every subsequent step up to the horizon
    (in particular at the terminal step `n - 1` when `n > 0`). -/
def GoalRetaining (target : Target)
    (starts : List StartConfig)
    (run : StartConfig → Trajectory)
    (n : Nat) : Prop :=
  ∀ s ∈ starts,
    (∃ t₀ < n, (run s) t₀ = target.state ∧ ∀ t, t₀ ≤ t → t < n → (run s) t = target.state)

/-- Helper: if `starts` contains at least two distinct elements `a ≠ b`, then
    every element `s ∈ starts` has at least one distinct peer `s' ∈ starts`. -/
theorem exists_distinct_peer {starts : List StartConfig}
    (h_pair : ∃ a ∈ starts, ∃ b ∈ starts, a ≠ b)
    {s : StartConfig} (_hs : s ∈ starts) :
    ∃ s' ∈ starts, s' ≠ s := by
  rcases h_pair with ⟨a, ha, b, hb, hab⟩
  by_cases hsa : a = s
  · refine ⟨b, hb, ?_⟩
    intro hbs
    exact hab (hsa.trans hbs.symm)
  · exact ⟨a, ha, hsa⟩

/-- **Theorem 1**: Non-vacuous Plasticity implies GoalDirected without requiring
    an extra redundant `SelfConverges` hypothesis. -/
theorem plastic_implies_goal_directed
    (target : Target)
    (starts : List StartConfig)
    (run : StartConfig → Trajectory)
    (n : Nat)
    (h_plastic : Plastic target starts run n) :
    GoalDirected target starts run n := by
  intro s hs
  rcases h_plastic with ⟨h_pair, h_conv⟩
  rcases exists_distinct_peer h_pair hs with ⟨s', hs', hne⟩
  rcases h_conv s hs s' hs' hne.symm with ⟨t₁, ht₁, _, _, h_hit, _⟩
  exact ⟨t₁, ht₁, h_hit⟩

/-- **Theorem 2 (Main)**: Uniform Persistence + Plasticity → Goal-Retaining Convergence.
    Both `h_persist` and `h_plastic` are essential in the proof: plasticity yields
    the hitting time `t₀ < n` and persistence guarantees retention for all `t ∈ [t₀, n)`. -/
theorem persistence_and_plasticity_implies_goal_retaining
    (target : Target)
    (starts : List StartConfig)
    (run : StartConfig → Trajectory)
    (n : Nat)
    (h_persist : UniformlyPersistent target starts run n)
    (h_plastic : Plastic target starts run n) :
    GoalRetaining target starts run n := by
  intro s hs
  have h_gd := plastic_implies_goal_directed target starts run n h_plastic s hs
  rcases h_gd with ⟨t₀, ht₀, h_hit⟩
  refine ⟨t₀, ht₀, h_hit, ?_⟩
  exact h_persist s hs t₀ ht₀ h_hit

/-- **Corollary (Terminal-Step Retention)**: Under uniform persistence and plasticity
    on any non-empty horizon `n > 0`, every start ends at `target.state` at step `n - 1`. -/
theorem terminal_state_is_target
    (target : Target)
    (starts : List StartConfig)
    (run : StartConfig → Trajectory)
    (n : Nat)
    (hn : 0 < n)
    (h_persist : UniformlyPersistent target starts run n)
    (h_plastic : Plastic target starts run n) :
    ∀ s ∈ starts, (run s) (n - 1) = target.state := by
  intro s hs
  rcases persistence_and_plasticity_implies_goal_retaining target starts run n h_persist h_plastic s hs
    with ⟨t₀, ht₀, _, h_stay⟩
  exact h_stay (n - 1) (by omega) (by omega)

#print axioms plastic_implies_goal_directed
#print axioms persistence_and_plasticity_implies_goal_retaining
#print axioms terminal_state_is_target

end HummblFormalization.McShea
