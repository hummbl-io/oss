# PROPRIETARY-METHODS.md — proprietary scope manifest

This manifest is the only instrument that moves work into the proprietary
scope defined in `LICENSE`. Scope moves only by an entry here — never by
an edit to `LICENSE` alone.

## Entry rule

- Entries name files or sections; a directory may be named only where
  every file in it implements the method. The entry attestation runs both
  ways — every implementing file named, nothing named that doesn't
  implement.
- Where one file implements both an open-scope component and a listed
  method, the entry covers the method's portions and the open portions
  remain open; if the portions cannot be separated in the file as written,
  the entry names the file in full and says so — that over-claim is
  deliberate and dated, and refactoring the file restores the boundary.
- An entry certifies the method was first developed after 2026-11-14;
  renaming or refactoring an existing open-scope method does not make it
  a new method.
- An entry records the method's creation (first-commit) date; the
  proprietary scope runs from that date provided the entry is made within
  30 days of it. A method that is never entered, or is entered after the
  window, remains in the open scope.
- Entries are dated and append-only. An entry is removed only by an
  explicit act recorded here with its date.

Scope start, minuted: the proprietary scope starts at the L1 date
(2026-11-14), not F3's adoption (2026-11-01), because F3 set the direction
for the estate generally while this repo's per-repo ruling — the act that
governs this repo, per the krineia precedent that a fleet-level act is
not a per-repo decision until the principal rules per repo — is L1; work
written between the two dates was written under this repo's then-open
state.

## Entries

None. As of 2026-11-14, a contents audit verified that every code file in
this repository is engine, format, harness, or test code (the only named
method is the scalar baseline reference implementation). No proprietary
method exists in this repository yet; Stage 2/3 methods are entered here
as they are built.
