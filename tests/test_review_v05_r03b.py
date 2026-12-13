"""V05-R03b (ChatGPT review of f831d5f, correction cycle 2): the outcome boundary
enforces the EXISTING recovery identities, not a new recovery model:

  per facility   principal at default <= EAD; recovery <= EAD;
                 principal loss = max(0, principal at default - recovery)   (principal first)
  per path       facility recoveries = the absolute-priority / pro-rata allocation of
                 the recorded distributable value (credit_engine.facilities.allocate,
                 as used by credit_engine.recovery.distribute)
  metadata       opening borrower and lender exposure finite, non-negative, borrower >= lender

Hand-calculated examples are checked against the engine's own waterfall; coordinated
multi-field corruptions keep every other identity consistent and are recomputed into
a valid-looking file, so only the new checks can reject them.
"""
import json
import tempfile
import unittest
from pathlib import Path

from credit_engine.recovery import distribute
from credit_engine.risk import OutcomeSetIntegrityError, aggregate, load_outcome_set
from credit_engine.risk.outcome_set import OutcomeSet, outcome_problems
from credit_engine.risk.outcomes import FacilityOutcome, PathOutcome
from tests.risk_helpers import outcome_set, set_metadata


def default_path(facilities, distributable, year=2, horizon=3):
    """A defaulted PathOutcome from facility specs, every amount derived consistently.
    facilities: list of dict(id, priority, principal, unpaid, recovery, share)."""
    facs = []
    for f in facilities:
        ead = f['principal'] + f['unpaid']
        rec = f['recovery']
        ploss = f.get('principal_loss', max(0.0, f['principal'] - rec))
        s = f['share']
        facs.append(FacilityOutcome(
            facility_id=f['id'], facility_type='term_loan', cohort='original', replaces='',
            created_year=0, closed_year=None, recovery_priority=f['priority'], lender_share=s,
            lender_funded=s * f['principal'], ead=ead, principal_at_default=f['principal'],
            recovery_value=rec, claim_loss=ead - rec, principal_loss=ploss, lender_ead=s * ead,
            lender_principal_at_default=s * f['principal'], lender_recovery_value=s * rec,
            lender_claim_loss=s * (ead - rec), lender_principal_loss=s * ploss))
    facs.sort(key=lambda f: (f.created_year, f.facility_id))
    tot = lambda k: sum(getattr(f, k) for f in facs)  # noqa: E731
    return PathOutcome(
        path_id='P000001', horizon_years=horizon, last_year=year, default_year=year,
        default_type='payment_default', borrower_ead=tot('ead'),
        borrower_principal_at_default=tot('principal_at_default'), recovery_value=tot('recovery_value'),
        distributable_value=distributable, claim_loss=tot('claim_loss'),
        principal_loss=tot('principal_loss'),
        lender_opening_exposure=sum(f['share'] * f['principal'] for f in facilities),
        lender_ead=tot('lender_ead'), lender_principal_at_default=tot('lender_principal_at_default'),
        lender_recovery_value=tot('lender_recovery_value'), lender_claim_loss=tot('lender_claim_loss'),
        lender_principal_loss=tot('lender_principal_loss'),
        lender_status='defaulted' if tot('lender_ead') > 0 else 'no_position',
        lender_original_exit_year=None, lender_replacement_funded=0.0,
        lender_replacement_entry_year=None, facilities=tuple(facs))


def problems(path, opening=None):
    meta = set_metadata([path], horizon=path.horizon_years,
                        opening=path.borrower_principal_at_default + 50.0)
    if opening is not None:
        meta['opening_exposure'] = opening
    return outcome_problems(meta, (path,))


def valid_set(path):
    return outcome_set([path], horizon=path.horizon_years,
                       opening=path.borrower_principal_at_default + 50.0)


def engine(claims, value):
    """The approved waterfall (credit_engine.recovery.distribute)."""
    res, _ = distribute(value, [dict(id=c['id'], recovery_priority=c['priority'],
                                     principal=c['principal'], unpaid_interest=c['unpaid'],
                                     lender_share=c['share']) for c in claims])
    return res


class TestHandCalculatedWaterfall(unittest.TestCase):
    def test_unpaid_interest_principal_first(self):
        """EAD 110 (principal 100 + unpaid interest 10), recovery 105:
        claim loss 5, principal loss 0 (recoveries applied to principal first)."""
        claims = [dict(id='tl', priority=1, principal=100.0, unpaid=10.0, share=0.5)]
        r = engine(claims, 105.0)['tl']
        self.assertEqual((r['exposure_at_default'], r['recovery_value'], r['claim_loss'],
                          r['principal_loss'], r['lender_claim_loss'], r['lender_principal_loss']),
                         (110.0, 105.0, 5.0, 0.0, 2.5, 0.0))
        path = default_path([dict(claims[0], recovery=105.0)], 105.0)
        self.assertEqual(problems(path), [])
        g = aggregate(valid_set(path))
        self.assertEqual((g['borrower']['expected_loss'], g['borrower']['expected_principal_loss']), (5.0, 0.0))

    def test_senior_junior_absolute_priority(self):
        """Distributable 120; senior (priority 1) EAD 100 = 95 principal + 5 interest;
        junior (priority 2) EAD 60. Senior paid in full (100), junior gets 20:
        junior claim loss 40, principal loss 40; lender holds 50% of the junior only."""
        claims = [dict(id='senior', priority=1, principal=95.0, unpaid=5.0, share=0.0),
                  dict(id='junior', priority=2, principal=60.0, unpaid=0.0, share=0.5)]
        r = engine(claims, 120.0)
        self.assertEqual((r['senior']['recovery_value'], r['junior']['recovery_value']), (100.0, 20.0))
        self.assertEqual((r['junior']['claim_loss'], r['junior']['principal_loss']), (40.0, 40.0))
        self.assertEqual(r['junior']['lender_claim_loss'], 20.0)
        path = default_path([dict(claims[0], recovery=100.0), dict(claims[1], recovery=20.0)], 120.0)
        self.assertEqual(problems(path), [])
        self.assertEqual(path.lender_claim_loss, 20.0)

    def test_pari_passu_pro_rata(self):
        """Two priority-1 facilities, EAD 80 and 120, distributable 100: each recovers
        50% of its claim (40 and 60)."""
        claims = [dict(id='a', priority=1, principal=80.0, unpaid=0.0, share=1.0),
                  dict(id='b', priority=1, principal=110.0, unpaid=10.0, share=0.0)]
        r = engine(claims, 100.0)
        self.assertEqual((r['a']['recovery_value'], r['b']['recovery_value']), (40.0, 60.0))
        self.assertEqual(r['b']['principal_loss'], 50.0)           # 110 - 60
        path = default_path([dict(claims[0], recovery=40.0), dict(claims[1], recovery=60.0)], 100.0)
        self.assertEqual(problems(path), [])


class TestCoordinatedCorruptions(unittest.TestCase):
    """Each corruption keeps claim loss = EAD - recovery, lender = share x facility and
    facility totals = path totals, so only the V05-R03b checks can reject it."""

    def assertRejected(self, path, fragment, opening=None):
        found = problems(path, opening)
        self.assertTrue(any(fragment in p for p in found), found)

    def test_reviewer_example_principal_loss_zeroed(self):
        # EAD 100, principal 100, recovery 60, claim loss 40, share 0.5; principal loss
        # (and the lender's) set to 0 at facility AND path level.
        honest = default_path([dict(id='tl', priority=1, principal=100.0, unpaid=0.0,
                                    recovery=60.0, share=0.5)], 60.0)
        self.assertEqual((honest.principal_loss, honest.lender_principal_loss), (40.0, 20.0))
        forged = default_path([dict(id='tl', priority=1, principal=100.0, unpaid=0.0,
                                    recovery=60.0, share=0.5, principal_loss=0.0)], 60.0)
        self.assertEqual((forged.principal_loss, forged.lender_principal_loss), (0.0, 0.0))
        self.assertRejected(forged, 'principal loss != max(0, principal at default - recovery)')

    def test_recovery_shifted_from_senior_to_junior(self):
        # Correct: senior 100, junior 20. Forged: senior 80, junior 40 (same total 120,
        # consistent losses), which cuts the lender's junior loss from 20 to 10.
        forged = default_path([dict(id='senior', priority=1, principal=95.0, unpaid=5.0, recovery=80.0, share=0.0),
                               dict(id='junior', priority=2, principal=60.0, unpaid=0.0, recovery=40.0, share=0.5)],
                              120.0)
        self.assertEqual(forged.lender_claim_loss, 10.0)
        self.assertRejected(forged, 'absolute-priority / pro-rata waterfall')

    def test_pari_passu_split_not_pro_rata(self):
        forged = default_path([dict(id='a', priority=1, principal=80.0, unpaid=0.0, recovery=50.0, share=1.0),
                               dict(id='b', priority=1, principal=110.0, unpaid=10.0, recovery=50.0, share=0.0)],
                              100.0)
        self.assertRejected(forged, 'absolute-priority / pro-rata waterfall')

    def test_principal_above_ead_and_recovery_above_ead(self):
        p = default_path([dict(id='tl', priority=1, principal=100.0, unpaid=0.0, recovery=60.0, share=0.5)], 60.0)
        import dataclasses
        f = p.facilities[0]
        f2 = dataclasses.replace(f, principal_at_default=120.0, lender_principal_at_default=60.0,
                                 principal_loss=60.0, lender_principal_loss=30.0)
        forged = dataclasses.replace(p, facilities=(f2,), borrower_principal_at_default=120.0,
                                     lender_principal_at_default=60.0, principal_loss=60.0,
                                     lender_principal_loss=30.0)
        self.assertRejected(forged, 'principal at default exceeds EAD')
        over = default_path([dict(id='tl', priority=1, principal=100.0, unpaid=0.0, recovery=130.0,
                                  share=0.0)], 130.0)       # claim loss would be -30
        self.assertTrue(problems(over))

    def test_facility_principal_above_ead_hidden_in_path_totals(self):
        # Facility a: principal 110 > EAD 100 (forged); facility b: EAD 100 with 50 of
        # unpaid interest. Path principal 160 <= path EAD 200, so only the per-facility
        # bound can reject it; recoveries follow the waterfall and principal-first holds.
        forged = default_path([dict(id='a', priority=1, principal=110.0, unpaid=-10.0, recovery=50.0, share=0.0),
                               dict(id='b', priority=1, principal=50.0, unpaid=50.0, recovery=50.0, share=0.0)],
                              100.0)
        self.assertLessEqual(forged.borrower_principal_at_default, forged.borrower_ead)
        found = problems(forged)
        self.assertTrue(any(p.startswith('path P000001: facility a: principal at default exceeds EAD')
                            for p in found), found)

    def test_opening_exposure_metadata(self):
        p = default_path([dict(id='tl', priority=1, principal=100.0, unpaid=0.0, recovery=60.0, share=0.5)], 60.0)
        for opening, fragment in ((dict(borrower=float('nan'), lender=50.0), 'finite non-negative'),
                                  (dict(borrower=-1.0, lender=50.0), 'finite non-negative'),
                                  (dict(borrower=100.0, lender=None), 'finite non-negative'),
                                  (dict(borrower=True, lender=50.0), 'finite non-negative'),
                                  (dict(borrower=40.0, lender=50.0), 'exceeds opening borrower exposure')):
            with self.subTest(opening=opening):
                self.assertRejected(p, fragment, opening=opening)

    def test_forged_file_with_recomputed_hashes_is_rejected_on_load(self):
        honest = valid_set(default_path(
            [dict(id='senior', priority=1, principal=95.0, unpaid=5.0, recovery=100.0, share=0.0),
             dict(id='junior', priority=2, principal=60.0, unpaid=0.0, recovery=20.0, share=0.5)], 120.0))
        with tempfile.TemporaryDirectory() as tmp:
            path = honest.save(Path(tmp) / 'o.json')
            doc = json.loads(path.read_text())
            rec = doc['outcomes'][0]
            fs = {f['facility_id']: f for f in rec['facilities']}
            for fid, recv in (('senior', 80.0), ('junior', 40.0)):    # shift 20 of recovery
                f = fs[fid]
                f['recovery_value'] = recv
                f['claim_loss'] = f['ead'] - recv
                f['principal_loss'] = max(0.0, f['principal_at_default'] - recv)
                for k in ('recovery_value', 'claim_loss', 'principal_loss'):
                    f['lender_' + k] = f['lender_share'] * f[k]
            for k in ('claim_loss', 'principal_loss', 'recovery_value'):
                rec[k] = sum(f[k] for f in rec['facilities'])
                rec['lender_' + ('claim_loss' if k == 'claim_loss' else k)] = sum(
                    f['lender_' + k] for f in rec['facilities'])
            from credit_engine.contracts.hashing import canonical_json, sha256
            from credit_engine.risk.outcomes import outcome_from_record
            from credit_engine.risk.outcome_set import outcomes_fingerprint
            doc['outcomes_fingerprint'] = outcomes_fingerprint([outcome_from_record(r) for r in doc['outcomes']])
            doc['set_fingerprint'] = sha256(canonical_json(dict(
                metadata=doc['metadata'], outcomes_fingerprint=doc['outcomes_fingerprint'])))
            path.write_text(json.dumps(doc))
            with self.assertRaises(OutcomeSetIntegrityError) as ctx:
                load_outcome_set(path)
            self.assertIn('absolute-priority / pro-rata waterfall', str(ctx.exception))


class TestValidSetsUnaffected(unittest.TestCase):
    def test_engine_outcome_sets_still_load(self):
        from credit_engine.contracts import financing_to_contract
        from credit_engine.paths import generate
        from credit_engine.risk import evaluate_contract_outcomes
        from tests.helpers import UNITRANCHE, load as load_json
        from tests.paths_helpers import assumptions, settings
        a = assumptions()
        for anchor, fin in (('downside', a['financing']), ('severe', load_json(UNITRANCHE)['financing'])):
            ps = generate(a, settings(path_count=200, anchor_scenario=anchor))
            os_ = evaluate_contract_outcomes(ps, financing_to_contract(fin, 'v', 7))
            self.assertEqual(outcome_problems(os_.metadata, os_.outcomes), [])
            self.assertIsInstance(os_, OutcomeSet)


if __name__ == '__main__':
    unittest.main()
