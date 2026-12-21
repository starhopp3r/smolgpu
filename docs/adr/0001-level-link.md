# Preserve literal bytes over a link with no strobe

Unmodified smolcpu exposes a held byte, not an observable event per OUT, so an always-active command range would break the stock counter. Only the first real `00` followed by distinct changes `25 5A 3C` unlocks extended interpretation; display partial matches literally without timeout, and lock raw until B reset on any mismatch. A program with that exact startup collision can send `01` first after idle to force literal mode.

## Consequences

- Independent clocks require two flops per bit, no functional fanout from stage one except stage two, and four equal valid whole-byte samples after flushing reset fill. This filters short transitions, not arbitrary skew or metastability. Exercise repeated OUTs, nonzero first sample, zero mid-key, phase, skew, glitches, DEBUG and A-only reset.
- Decode the first valid sample and subsequent changes, not instruction timing. Alternating tags make repeated data visible: `A1 BB A1 BB` writes `1B` twice. A missing transition can go undetected. No timeout on legitimate stalls.
- Hold ordinary symbols ≥2 µs, `Bn` ≥40 µs, boundary requests and must-show levels ≥20 ms at the pins. Verify actual host traces, including adjacent OUTs. Early changes during pending BEGIN, PRESENT or EXIT are consumed without replay.
- **Correction to the original §4 recovery recipe:** if `00` was ignored during a pending transition, repeating `00` produces no event. In known extended mode with uncertain parser state, drain ≥20 ms, send `01` ≥2 µs, `00` ≥20 ms, then `90` ≥20 ms and prime both pages. `01` is deliberately invalid inside graphics and may appear briefly as hex outside it. Test this recovery even if the wire already holds `00` or `01`. It adds no token to the normal combined program. For an unknown startup profile use coordinated reset, zero and the key.
- Regression fixtures: smoke bytes `11 2A 63 10 64 00`, arithmetic `17 + 13 = 2A` (hex), stock counter `00…FF`, and unlock then `80` and HLT. Check assembler and timing against the fabricated revision, not the predictions in the brief. `C0…FF` outside graphics remain literals, not a second motion renderer.
