"""Anchored fingerprinting for privacy-preserving duplicate-financing detection
of tokenized invoices.

Modules
-------
invoice        Invoice data model and raw serialisation.
normalize      Canonicalisation of identifiers, names and dates.
fingerprint    Baseline schemes and the anchored multi-probe scheme.
oprf           2HashDH oblivious PRF (single- and multi-server).
registry       Registry service: rate limiting, matching, exposure check.
data           Synthetic invoice-book generator.
manipulations  Adversarial re-submission transformations.
"""

__version__ = "0.1.0"
