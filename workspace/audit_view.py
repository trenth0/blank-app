"""Single-path audit tables and FACTUAL differences between Deal A and Deal B.

Everything is read from the replayed DatedResult (ledger rows, dated events, snapshots,
default record) and the outcome. The "differences" are factual statements of what the two
ledgers record (dates, events, amounts), not causal narratives.
"""


def ledger_rows(result):
    return [dict(r) for r in result.ledger] if result is not None else []


def event_rows(result):
    return [dict(e) for e in result.events] if result is not None else []


def snapshot_rows(result):
    if result is None:
        return []
    return [dict(measurement_date=s.measurement_date, availability_date=s.availability_date,
                 released_ltm_ebitda=s.ltm_ebitda, ltm_source=s.ltm_source, debt=s.debt,
                 cash=s.cash) for s in result.snapshots]


def claims_rows(outcome):
    return [dict(facility=f.facility_id, status=f.status_at_end, rank=f.recovery_priority,
                 principal=f.principal, accrued_pik=f.accrued_pik,
                 accrued_cash_interest=f.accrued_cash_interest,
                 unpaid_cash_interest=f.unpaid_cash_interest,
                 fees=f.accrued_fees + f.unpaid_fees, claim_ead=f.ead, recovery=f.recovery,
                 claim_loss=f.claim_loss, lender_share=f.lender_share,
                 lender_claim_loss=f.lender_claim_loss) for f in outcome.facilities]


def recovery_summary(outcome):
    if not outcome.defaulted:
        return None
    m = dict(outcome.valuation_measure or ())
    return dict(default_date=outcome.default_date, default_type=outcome.default_type,
                first_missed_obligation=outcome.first_missed_obligation,
                released_ltm_ebitda=m.get('ebitda'), measured=m.get('measurement_date'),
                released=m.get('availability_date'), source=m.get('source'),
                enterprise_value=outcome.enterprise_value,
                distributable_value=outcome.distributable_value,
                residual_equity_value=outcome.residual_equity_value,
                recovery_date=outcome.recovery_date, recovery=outcome.recovery,
                claim_loss=outcome.claim_loss, lender_claim_loss=outcome.lender_claim_loss,
                recovery_status=outcome.recovery_status, recovery_reason=outcome.recovery_reason)


def _ledger_at(result, d):
    rows = [r for r in result.ledger if r['date'] <= d]
    return rows[-1] if rows else None


def _sum(result, kind, until):
    return sum(e['amount'] for e in result.events if e['kind'] == kind and e['date'] <= until)


def differences(audit):
    """Factual statements comparing the two replays of one path."""
    a, b = audit['deal_a'], audit['deal_b']
    oa, ob = a['outcome'], b['outcome']
    ra, rb = a['result'], b['result']
    out = []
    for lab, o in (('Deal A', oa), ('Deal B', ob)):
        if o.status == 'refused':
            out.append(f'{lab}: execution refused by the backend: {o.refusal_reason}')
        elif o.defaulted:
            fm = o.first_missed_obligation
            out.append(f'{lab}: {o.default_type} on {o.default_date}; first missed obligation '
                       f'{fm[0]} of {fm[1]} ({fm[2]:.4f} USD m); cash after default '
                       f'{o.cash_after_default:.4f}.')
        else:
            out.append(f'{lab}: no default by the horizon.')
    if ra is None or rb is None:
        return out
    dates = [o.default_date for o in (oa, ob) if o.defaulted]
    if not dates:
        return out
    d = min(dates)
    la, lb = _ledger_at(ra, d), _ledger_at(rb, d)
    if la and lb:
        out.append(f'Ledger at {d}: closing cash A {la["closing_cash"]:.4f} vs B '
                   f'{lb["closing_cash"]:.4f}; total debt A {la["debt"]:.4f} vs B '
                   f'{lb["debt"]:.4f} (USD m).')
    for kind, label in (('revolver_draw', 'revolver draws'), ('interest_paid', 'cash interest paid'),
                        ('scheduled_principal_paid', 'scheduled principal paid'),
                        ('sweep_paid', 'cash sweep paid'), ('commitment_fee_paid',
                                                            'commitment fees paid'),
                        ('pik_capitalized', 'PIK capitalized')):
        x, y = _sum(ra, kind, d), _sum(rb, kind, d)
        if abs(x - y) > 1e-9:
            out.append(f'Up to {d}: {label} A {x:.4f} vs B {y:.4f} (USD m, from dated events).')
    for lab, r_ in (('A', ra), ('B', rb)):
        same_day = [e for e in r_.events if e['date'] == d]
        if same_day:
            out.append(f'Events on {d} under Deal {lab}: ' + '; '.join(
                f'{e["kind"]} {e.get("facility") or ""} {e.get("amount", 0):.4f}'
                for e in same_day[:8]))
    return out


BALANCE_SIGNS = {'funding': 1, 'revolver_draw': 1, 'pik_capitalized': 1,
                 'replacement_funding': 1, 'scheduled_principal_paid': -1,
                 'revolver_repayment': -1, 'sweep_paid': -1, 'maturity_principal_paid': -1,
                 'maturity_refinanced': -1}


def facility_balances(result, tol=1e-6):
    """Per-facility principal by ledger date, as the running sum of the backend's dated
    balance events. Shown ONLY if, at every ledger date, the facilities sum to the ledger's
    own total debt; otherwise (None, reason) - never an unreconciled figure."""
    if result is None:
        return None, 'no replay result'
    bal, rows, i = {}, [], 0
    events = sorted(result.events, key=lambda e: e['date'])
    for led in result.ledger:
        while i < len(events) and events[i]['date'] <= led['date']:
            e = events[i]
            sign = BALANCE_SIGNS.get(e['kind'])
            if sign and e.get('facility'):
                bal[e['facility']] = bal.get(e['facility'], 0.0) + sign * (e.get('amount') or 0.0)
            i += 1
        total = sum(bal.values())
        if abs(total - led['debt']) > tol * max(1.0, abs(led['debt'])):
            return None, (f'facility events do not reconcile to the ledger debt at '
                          f'{led["date"]} ({total:.6f} vs {led["debt"]:.6f}); balances not '
                          'shown')
        rows.append(dict(date=led['date'], **{k: round(v, 10) for k, v in bal.items()},
                         total_debt=led['debt']))
    return rows, None
