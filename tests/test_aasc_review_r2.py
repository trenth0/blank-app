"""PR #21 independent re-review, AASC-I-R07 (pure logic; runs in every CI job).

R07a  the new-rationale rule for a changed APPROVED anchor compares against the last approved
      record that still applies, even through intervening proposals or a removal, and the same
      rule is enforced when an event history is restored.
R07b  linear working revisions: an edit or merge is always made from the CURRENT version;
      branching from an earlier (approved) version is refused, so an intervening change or
      withdrawal can never be bypassed; restored files must be linear too. Historical versions
      stay read-only. The accepted carry-forward of approvals on unchanged points is preserved.
"""
import copy
import json
import unittest

from credit_engine.aasc import AascError, AnchorLedger, ForecastLedger, examples
from credit_engine.aasc.canonical import fingerprint

P = dict(bear=0.1, base=0.5, bull=0.9)
P2 = dict(bear=0.2, base=0.5, bull=0.9)
KEY = ('base', 'revenue_growth', 1)


def ledger():
    led = ForecastLedger(examples.DEAL_ID)
    led.import_original(examples.synthetic_points(), 'Ana', 'example', kind='synthetic_example')
    return led


def edit(led, value, **kw):
    return led.edit([dict(scenario_id='base', driver_id='revenue_growth', period_index=1,
                          value=value)], 'Ana', 'n', **kw)


class TestR07RationaleThroughProposals(unittest.TestCase):
    def test_approve_propose_approve_needs_a_new_rationale(self):
        a = AnchorLedger(ledger())
        a.set('revenue_growth', 1, P, 'Ana', 'one in ten', 'approved')
        a.set('revenue_growth', 1, P2, 'Ana', 'one in ten', 'proposed')      # intermediate
        with self.assertRaises(AascError) as e:
            a.set('revenue_growth', 1, P2, 'Ana', 'one in ten', 'approved')
        self.assertIn('new rationale', ' '.join(e.exception.problems))
        a.set('revenue_growth', 1, P2, 'Ana', 'milder bear after review', 'approved')
        self.assertEqual(a.status('revenue_growth', 1), 'approved')

    def test_a_removal_does_not_reset_the_rule(self):
        a = AnchorLedger(ledger())
        a.set('revenue_growth', 1, P, 'Ana', 'one in ten', 'approved')
        a.remove('revenue_growth', 1, 'Ana')
        with self.assertRaises(AascError):
            a.set('revenue_growth', 1, P2, 'Ana', 'one in ten', 'approved')

    def test_re_approving_the_same_percentiles_or_after_staleness_is_allowed(self):
        led = ledger()
        a = AnchorLedger(led)
        a.set('revenue_growth', 1, P, 'Ana', 'one in ten', 'approved')
        a.set('revenue_growth', 1, P, 'Ben', 'one in ten', 'approved')       # same assumption
        edit(led, 0.11)                                                     # old one is stale
        a.set('revenue_growth', 1, P2, 'Ana', 'one in ten', 'approved')
        self.assertEqual(a.status('revenue_growth', 1), 'approved')

    def test_restore_enforces_the_same_rule(self):
        led = ledger()
        a = AnchorLedger(led)
        a.set('revenue_growth', 1, P, 'Ana', 'one in ten', 'approved')
        a.set('revenue_growth', 1, P2, 'Ana', 'x', 'proposed')
        a.set('revenue_growth', 1, P2, 'Ana', 'new words', 'approved')
        doc = json.loads(json.dumps(a.to_document()))
        self.assertEqual(AnchorLedger.from_document(doc, led).history(), a.history())
        doc['events'][2]['rationale'] = 'one in ten'                       # forged bypass
        with self.assertRaises(AascError):                                  # fingerprint catches it
            AnchorLedger.from_document(doc, led)
        from credit_engine.aasc.calibration import calibration_fingerprint
        doc['events'][2]['calibration_fingerprint'] = calibration_fingerprint(led.deal_id,
                                                                              doc['events'][2])
        with self.assertRaises(AascError) as e:                             # and so does the rule
            AnchorLedger.from_document(doc, led)
        self.assertIn('new rationale', ' '.join(e.exception.problems))


class TestR07LinearRevisions(unittest.TestCase):
    def test_edit_and_merge_from_an_earlier_version_are_refused(self):
        led = ledger()
        led.approve(*KEY, 'Ana')
        edit(led, 0.12)                                                     # v2 changes it
        with self.assertRaises(AascError) as e:
            edit(led, 0.10, parent=1)                                       # branch from v1
        self.assertIn('current version', ' '.join(e.exception.problems))
        from credit_engine.aasc.schema import new_point
        pt = new_point('bull', 'ebitda_margin', 3, 0.31)
        with self.assertRaises(AascError):
            led.import_merge([pt], 'Ana', 'x', parent=1)
        with self.assertRaises(AascError):
            led.merge_problems([pt], parent=1)
        self.assertEqual(len(led.versions), 2)
        self.assertEqual(led.approval_state(*KEY), 'stale')

    def test_withdrawal_cannot_be_bypassed_by_branching(self):
        led = ledger()
        led.approve(*KEY, 'Ana')
        edit(led, 0.12)
        edit(led, 0.10)                     # back to the old number: stale, never resurrected
        self.assertEqual(led.approval_state(*KEY), 'stale')
        led.withdraw_approval(*KEY, 'Ana')
        with self.assertRaises(AascError):
            led.edit([dict(scenario_id='bull', driver_id='ebitda_margin', period_index=3,
                           value=0.31)], 'Ana', 'n', parent=1)
        self.assertEqual(led.approval_state(*KEY), 'unreviewed')

    def test_explicit_current_parent_and_unchanged_carry_forward_still_work(self):
        led = ledger()
        led.approve(*KEY, 'Ana')
        led.edit([dict(scenario_id='bull', driver_id='ebitda_margin', period_index=3,
                       value=0.31)], 'Ana', 'unrelated', parent=1)          # 1 is current
        self.assertEqual(led.approval_state(*KEY), 'approved')
        self.assertEqual(led.approval_state(*KEY, version=1), 'approved')   # history read-only

    def test_restored_files_must_be_linear(self):
        led = ledger()
        edit(led, 0.12)
        edit(led, 0.13)
        doc = json.loads(json.dumps(led.to_document()))
        self.assertEqual(len(ForecastLedger.from_document(doc).versions), 3)
        bad = copy.deepcopy(doc)
        bad['versions'][2]['content']['parent_version'] = 1                 # v3 branched from v1
        from credit_engine.aasc.versions import ForecastSnapshot
        snap = ForecastSnapshot(bad['versions'][2]['content'], bad['versions'][2]['meta'])
        bad['versions'][2]['fingerprint'] = snap.fingerprint
        bad['fingerprint'] = fingerprint({k: bad[k] for k in ('format', 'deal_id', 'versions',
                                                              'approval_events')})
        with self.assertRaises(AascError) as e:
            ForecastLedger.from_document(bad)
        self.assertIn('linear', ' '.join(e.exception.problems))


if __name__ == '__main__':
    unittest.main()
