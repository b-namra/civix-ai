# Prototype flood-risk model

The Phase 2 grid and per-road risk are decision-support prototypes. They are not flood extents, water-depth forecasts, official warnings, or safe-passage guarantees.

## Grid calculation

The approximately 400 m cells combine available factors with these nominal weights:

| Factor | Weight |
| --- | ---: |
| Rainfall signal | 0.50 |
| Station signal | 0.20 |
| River proximity | 0.18 |
| Static susceptibility | 0.12 |

Missing factors are excluded and the remaining weights are renormalized, rather than treating missing evidence as zero risk. Every cell exposes contributions, confidence, frame type, source category, and missing factors.

The bundled grid is `MODELLED_DEMO`: rainfall and static susceptibility are deterministic fixtures; station and river-proximity inputs are deliberately absent. A production calculation needs persisted observations, validated terrain/drainage data, calibrated thresholds, and documented evaluation.

`-3H` and `-1H` are observed windows, `NOW` is modelled current susceptibility, and `+1H`, `+3H`, `+6H` are predicted horizons. These labels describe temporal roles, not certainty.

Only trusted, active, high-confidence impassable evidence can hard-close a segment. Unverified citizen reports enter moderation as `PENDING` and cannot verify themselves.

## Known limitations

- Demo topology and values are synthetic fixtures around real Kathmandu coordinates.
- Water depth, vehicle clearance, terrain flow, drainage capacity, and uncertainty propagation are not modelled.
- Risk weights require local calibration and retrospective evaluation before operational use.
