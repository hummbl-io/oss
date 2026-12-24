# Copyright 2024-2026 Reuben Bowlby
# Licensed under the MIT License or the Apache License 2.0, at your option.
# See LICENSE-MIT and LICENSE-APACHE.
# SPDX-License-Identifier: MIT OR Apache-2.0

"""hummbl-lattice — domain-specific reasoning operator lattices.

Tools for building, validating, and rating Domain120 lattices:
domain-specific reasoning operator sets that generalize TRIZ's
40-principle structure across arbitrary domains of practice.

Quick start::

    from hummbl_lattice import Lattice, LatticeValidator, KappaCalculator

    # Validate a lattice
    validator = LatticeValidator()
    report = validator.validate("my_lattice.json")

    # Compute inter-rater reliability
    kappa = KappaCalculator()
    result = kappa.compute("ratings.csv")

    # Build a lattice programmatically
    lattice = Lattice(domain="Structural Engineering")
    lattice.add_operator(
        code="IN01",
        name="Seismic Load Path Inversion",
        family="IN",
        definition="Instead of designing for expected loads, trace the failure path backward.",
        base120_ancestor="IN3",
    )

MIT OR Apache-2.0. Copyright 2026 Reuben Bowlby.
"""

from __future__ import annotations

from hummbl_lattice.models import Lattice, LatticeOperator, CompositionMatrix
from hummbl_lattice.validator import LatticeValidator, ValidationReport
from hummbl_lattice.kappa import KappaCalculator, KappaResult

__version__ = "0.1.0"

__all__ = [
    "Lattice",
    "LatticeOperator",
    "CompositionMatrix",
    "LatticeValidator",
    "ValidationReport",
    "KappaCalculator",
    "KappaResult",
    "__version__",
]
