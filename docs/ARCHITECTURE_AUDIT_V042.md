# Architecture audit for contract-driven execution (V042-CONTRACTS)

**Scope.** A read-only review of the backend at `main` 885b4fa (V0.4.1 merged; 149 tests), made before adding the contract schema. The question: which components can be **preserved**, **extended** or **adapted** for the two-system design (PRODUCT_VISION.md), without rewriting validated financial calculations?

## 1. Summary

The current layering already matches the contract-driven target:
- **Layer A (economics):** operating paths, market and recovery assumptions;
- **Layer B (financing terms);**
- **Layer C (interventions):** not yet built.

V0.4.2 **adds a new layer in front of Layer B**: a versioned, provenance-carrying contract schema. A one-way adapter turns its *supported* subset into the existing financing inputs. **No financial calculation is changed in V0.4.2.** Unsupported contractual provisions are represented, flagged and refused for execution, never approximated.

## 2. Component review

| Component | Role today | Decision | Reason / future work |
|---|---|---|---|
| `credit_engine/waterfall.py` (annual cash flow, debt service, maturities, defaults) | Validated V0.3 engine; exact V0.2 equivalence | **Preserve** | Future contract mechanics (PIK policies, borrowing bases, covenants) become explicit, separately sequenced steps (docs/CONTRACT_EXECUTION_ARCHITECTURE.md), not edits buried in `step_year` |
| `credit_engine/facilities.py` (`FacilityState`, `allocate`, replacements) | Per-facility balances, priority allocation | **Preserve; extend later** | Contract-governed PIK needs per-facility state (toggle elections, capitalised-PIK tracking). It will be added as new state fields with tests |
| `credit_engine/inputs.py` (`FacilityTerms`, `FinancingStructure`) | Immutable engine-facing terms | **Preserve as the engine's internal interface** | The contract adapter targets this format via the V0.3 financing dict. Adding fields stays additive |
| `credit_engine/validation.py` | V0.3 input rules (+ R1 revolver PIK rejection) | **Preserve; reuse** | The contract adapter re-validates its output with the same rules (defence in depth) |
| `credit_engine/recovery.py`, `refinancing.py` | Waterfall and refinancing capacity | **Preserve** | F5/F7 decisions may later extend them |
| `credit_engine/reconciliation.py` | Cash and debt identities | **Preserve; mandatory** | Every future contract mechanic must keep these identities |
| `credit_engine/paths/*` (V0.4/V0.4.1) | Verified, immutable stochastic paths; financing-independent | **Preserve** | Contract versions bind to a path set by fingerprints; they never modify it |
| `credit_engine/legacy.py` | V0.2 → V0.3 upgrade | **Preserve** | The pattern is reused: V0.3 financing ↔ contract schema adapter |
| `model.py`, `simulate.py` CLIs | Deterministic and stochastic entry points | **Preserve; extend later** | Contract-based CLI and API entry points come in V0.10 |
| `assumptions.json` `financing` block | Engine-level terms | **Adapt** | It stays valid. The contract schema becomes the preferred *external* interface for deal terms (System B), with the financing block as its normalized execution form |

## 3. Gaps found

The contract schema must represent these; the engine can't yet execute them.

| Gap | Current engine behaviour | V0.4.2 schema treatment |
|---|---|---|
| Interest policies other than cash-pay and scheduled term-loan PIK | Fixed PIK rate on term loans only (R1) | Explicit policy enum; unsupported policies are flagged and refused |
| Origination fees / OID, amendment fees | Not modeled | Representable; refused for execution unless absent or zero (they would change sources and uses) |
| Borrowing base, draw stops (F2) | Revolver drawable to its commitment | Representable; refused for execution (F2 open) |
| Sweep step-downs by leverage | Fixed sweep % | Representable; refused for execution |
| Covenants, cures, remedies | Not modeled | Typed declarative rules with registries; **no covenant executes in V0.4.2**. Evaluating a contract with covenants requires an explicit acknowledgement that they are not executed, recorded in the trace |
| Sub-annual timing (quarterly tests, short cure periods) | Annual periods only | Representable; flagged as unsupported timing |
| Amendments effective during a simulated investment | Terms are fixed for the whole path | Versions record amendment context; mid-path execution is refused |
| Reference-rate benchmarks other than the scenario rate | One reference-rate path | Only `scenario_reference_rate` is supported |
| Sources and uses at origination | Opening cash is an operating (Layer A) input | Change requests flag dependencies on opening cash / sources and uses instead of changing them |

## 4. Interface decision

```
System B (future)  ──►  ContractVersion (versioned schema + provenance + issues)
                              │  validate → refuse unsupported / unresolved material terms
                              ▼
                        adapter: contract_to_financing()   (supported subset only)
                              ▼
                        V0.3 financing dict  ──► validate_financing ──► FinancingStructure ──► engine
```

- **One-way execution path.** The engine never reads provenance; provenance never affects numbers.
- **`financing_to_contract()`** converts existing financing inputs into contracts (legacy conversion). Round trips are exact for every supported term.
- **Traceability record:** path-set input fingerprint, path-set fingerprint, contract terms fingerprint, contract version fingerprint, engine and methodology versions.
