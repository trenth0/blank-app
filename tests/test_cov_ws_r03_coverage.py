"""WS-CV-R03: accurate execution coverage, source identity, conflicts and unit review."""
import copy
import unittest
from pathlib import Path

from workspace import cov_doc
from workspace import covenants as cv
from workspace.extraction import provider
from workspace.state import WorkspaceSession

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / 'examples' / 'deal_sheets' / 'deal_sheet_A.txt').read_text()
EX = provider.OfflineDeterministicExtractor()
WHO = 'analyst'
CT = 'covenant test and breach episodes'


def status(rows, cid):
    return next(r['status'] for r in rows if r['covenant'] == cid and r['clause'] == CT)


def report_with(label, population=None):
    pop = population or {'N': 10, 'executed': 10, 'not_executed_or_refused': 0}
    return {'covenants': {'C': dict(scope=dict(label=label, population=pop,
                                               reasons=['because']))}}


class TestExecutionCoverage(unittest.TestCase):
    def setUp(self):
        self.s = WorkspaceSession()
        self.s.load_covenant_example()
        self.s.settings.update(path_count=24)

    def test_confirmed_is_ready_not_executed_before_any_run(self):
        self.s.cov.confirm('A', WHO)
        self.assertIsNone(self.s.cov_run)
        rows = cv.execution_coverage(self.s.cov, 'A', *self.s.coverage_report('A'))
        self.assertEqual({r['status'] for r in rows if r['clause'] == CT}, {'confirmed_ready'})
        self.assertNotIn('executed_observationally', {r['status'] for r in rows})

    def test_executed_only_from_the_current_verified_report(self):
        for x in 'AB':
            self.s.cov.confirm(x, WHO)
        self.s.execute()
        rows = cv.execution_coverage(self.s.cov, 'A', *self.s.coverage_report('A'))
        self.assertEqual(status(rows, 'SPR'), 'executed_observationally')
        self.s.cov.set_notice('A', 'SPR', 'unknown')               # terms changed: stale
        rows = cv.execution_coverage(self.s.cov, 'A', *self.s.coverage_report('A'))
        self.assertEqual({r['status'] for r in rows if r['clause'] == CT},
                         {'unconfirmed'})                           # approval lost first
        self.s.cov.confirm('A', WHO)                               # reconfirmed, result stale
        rows = cv.execution_coverage(self.s.cov, 'A', *self.s.coverage_report('A'))
        self.assertEqual({r['status'] for r in rows if r['clause'] == CT}, {'stale'})

    def test_withdrawal_after_a_run_shows_unconfirmed_not_executed(self):
        for x in 'AB':
            self.s.cov.confirm(x, WHO)
        self.s.execute()
        self.s.cov.withdraw('B')
        rows = cv.execution_coverage(self.s.cov, 'B', *self.s.coverage_report('B'))
        self.assertEqual({r['status'] for r in rows if r['clause'] == CT}, {'unconfirmed'})

    def test_every_report_scope_maps_to_a_distinct_state(self):
        cw = cv.CovenantWorkspace()
        cw.add_covenant('A', 'min_liquidity', 'C')
        cw.confirm('A', WHO)
        for label, want in (('executed', 'executed_observationally'),
                            ('partially_executed', 'partially_executed'),
                            ('refused_by_monitor', 'refused'),
                            ('financially_refused', 'financially_refused'),
                            ('not_executed', 'unsupported')):
            pop = {'N': 10, 'executed': 4, 'not_executed_or_refused': 6} \
                if label == 'partially_executed' else None
            rows = cv.execution_coverage(cw, 'A', report_with(label, pop), False)
            self.assertEqual(status(rows, 'C'), want, label)
        partial = cv.execution_coverage(cw, 'A', report_with(
            'partially_executed', {'N': 10, 'executed': 4, 'not_executed_or_refused': 6}), False)
        self.assertIn('4 of 10', next(r['detail'] for r in partial if r['clause'] == CT))
        self.assertEqual(len({r for r in cv.EXECUTION_STATES}), len(cv.EXECUTION_STATES))

    def test_consequence_and_information_only_keep_their_states(self):
        for x in 'AB':
            self.s.cov.confirm(x, WHO)
        self.s.execute()
        rows = cv.execution_coverage(self.s.cov, 'A', *self.s.coverage_report('A'))
        self.assertTrue(any(r['status'] == 'consequence_not_executed' for r in rows))
        self.s.cov.package('A')['info_only'].append(dict(id='X', label='x', metric=None,
                                                         reason='unsupported', draft=None))
        rows = cv.execution_coverage(self.s.cov, 'A', *self.s.coverage_report('A'))
        self.assertEqual(next(r['status'] for r in rows if r['covenant'] == 'X'),
                         'information_only')

    def test_information_only_content_change_withdraws_confirmation(self):
        self.s.cov.confirm('A', WHO)
        self.s.cov.package('A')['info_only'].append(dict(id='X', label='x', metric=None,
                                                         reason='r1', draft=None))
        self.assertFalse(self.s.cov.is_confirmed('A'))
        self.s.cov.confirm('A', WHO)
        self.s.cov.package('A')['info_only'][0]['reason'] = 'r2 (content changed, same id)'
        self.assertFalse(self.s.cov.is_confirmed('A'))


def fresh():
    s = WorkspaceSession()
    s.ingest('A', 'sheet_A.txt', TEXT.encode(), EX)
    return s


def idx(s, field='leverage_covenant', side='A'):
    return next(c['index'] for c in cov_doc.clauses(s, side) if c['field'] == field)


class TestUnits(unittest.TestCase):
    def test_percentage_ratio_is_never_converted_silently(self):
        for text in ('Maximum leverage ratio of 150%', 'leverage not to exceed 150 percent'):
            p = cov_doc.propose_threshold(text, 'leverage_covenant')
            self.assertEqual(p['status'], 'unit_review', text)
            self.assertNotIn('value', p)
            self.assertIn('150', p['reason'])

    def test_unit_must_fit_the_clause_type(self):
        f = cov_doc.propose_threshold
        self.assertEqual(f('Maximum ratio of 5.5', 'leverage_covenant')['status'], 'unit_review')
        self.assertEqual(f('Minimum coverage of 2.0x', 'coverage_covenant')['value'], 2.0)
        self.assertEqual(f('Minimum liquidity of 2.0x', 'liquidity_requirement')['status'],
                         'unit_review')
        self.assertEqual(f('Maximum leverage of 10 million', 'leverage_covenant')['status'],
                         'unit_review')
        p = f('Minimum liquidity of $10,000,000', 'liquidity_requirement')
        self.assertEqual((p['status'], p['value'], p['unit']), ('proposed', 10.0, 'USD m'))
        p = f('Minimum liquidity of 25 million', 'liquidity_requirement')
        self.assertEqual((p['value'], p['unit']), (25.0, 'USD m'))
        p = f('Minimum liquidity of 500 thousand', 'liquidity_requirement')
        self.assertEqual(p['value'], 0.5)
        self.assertEqual(f('Minimum liquidity of 10', 'liquidity_requirement')['status'],
                         'unit_review')

    def test_adoption_with_unit_review_needs_explicit_resolution(self):
        s = fresh()
        i = idx(s)
        s.documents['A']['provisions'][i]['original_text'] = 'Maximum leverage ratio of 150%'
        row = next(c for c in cov_doc.clauses(s, 'A') if c['index'] == i)
        self.assertEqual(row['state'], 'ambiguous')
        self.assertIn('UNIT REVIEW', row['detail'])
        with self.assertRaises(cv.CovenantInputError):
            cov_doc.adopt(s, 'A', i, 'max_net_leverage', 'LEV', WHO, '2027-06-30')
        self.assertFalse(s.cov.has_covenants('A'))
        cov_doc.adopt(s, 'A', i, 'max_net_leverage', 'LEV', WHO, '2027-06-30',
                      resolved_value=1.5, resolution_note='150% means 1.50x here')
        c = s.cov.covenant('A', 'LEV')
        self.assertEqual(c['threshold']['schedule'][0]['value'], 1.5)
        pv = s.cov.package('A')['meta']['LEV']['provenance']
        self.assertEqual((pv['stated'], pv['proposal_status'], pv['normalized_value']),
                         ('150%', 'unit_review', 1.5))
        self.assertEqual(pv['unit_resolution'], '150% means 1.50x here')


class TestConflictsAndSource(unittest.TestCase):
    def test_duplicate_adoption_is_refused_unless_replaced_explicitly(self):
        s = fresh()
        i = idx(s)
        cov_doc.adopt(s, 'A', i, 'max_net_leverage', 'LEV', WHO)
        with self.assertRaises(cv.CovenantInputError):
            cov_doc.adopt(s, 'A', i, 'max_gross_leverage', 'LEV2', WHO)
        self.assertEqual(s.cov.ids('A'), ['LEV'])
        cov_doc.adopt(s, 'A', i, 'max_gross_leverage', 'LEV2', WHO, replace=True)
        self.assertEqual(s.cov.ids('A'), ['LEV2'])

    def test_adoption_and_information_only_cannot_both_hold(self):
        s = fresh()
        i = idx(s)
        cov_doc.adopt(s, 'A', i, 'max_net_leverage', 'LEV', WHO)
        with self.assertRaises(cv.CovenantInputError):
            cov_doc.retain_unsupported(s, 'A', i, 'cannot define', WHO)
        s2 = fresh()
        cov_doc.retain_unsupported(s2, 'A', i, 'cannot define', WHO)
        with self.assertRaises(cv.CovenantInputError):
            cov_doc.adopt(s2, 'A', i, 'max_net_leverage', 'LEV', WHO)
        cov_doc.adopt(s2, 'A', i, 'max_net_leverage', 'LEV', WHO, replace=True)
        self.assertEqual(s2.cov.package('A')['info_only'], [])
        s3 = fresh()
        cov_doc.adopt(s3, 'A', i, 'max_net_leverage', 'LEV', WHO)
        cov_doc.retain_unsupported(s3, 'A', i, 'now unsupported', WHO, replace=True)
        self.assertFalse(s3.cov.has_covenants('A'))
        self.assertEqual(len(s3.cov.package('A')['info_only']), 1)

    def test_contradictory_state_injected_into_a_package_is_flagged_as_conflict(self):
        s = fresh()
        i = idx(s)
        cov_doc.adopt(s, 'A', i, 'max_net_leverage', 'LEV', WHO)
        cl = cov_doc.clause_id(s.documents['A']['provisions'][i])
        sha = s.documents['A']['document_meta']['sha256']
        s.cov.package('A')['info_only'].append(dict(id='doc9', label='l', metric=None, reason='r',
                                                    draft=None, source=dict(clause_id=cl,
                                                                            document_sha256=sha)))
        row = next(c for c in cov_doc.clauses(s, 'A') if c['index'] == i)
        self.assertEqual(row['state'], 'conflict')
        self.assertTrue(row['conflicts'])

    def test_covenant_id_collision_is_refused(self):
        s = fresh()
        cov_doc.adopt(s, 'A', idx(s), 'max_net_leverage', 'LEV', WHO)
        j = idx(s, 'coverage_covenant') if any(c['field'] == 'coverage_covenant'
                                               for c in cov_doc.clauses(s, 'A')) else None
        if j is not None:
            with self.assertRaises(cv.CovenantInputError):
                cov_doc.adopt(s, 'A', j, 'min_interest_coverage', 'LEV', WHO)

    def test_clause_edited_in_place_makes_the_covenant_stale_by_clause_identity(self):
        s = fresh()
        i = idx(s)
        cov_doc.adopt(s, 'A', i, 'max_net_leverage', 'LEV', WHO, '2027-06-30')
        self.assertEqual(cov_doc.source_problems(s, ['A']), [])
        s.documents['A']['provisions'][i]['original_text'] += ' (amended)'   # same document hash
        self.assertEqual(len(cov_doc.source_problems(s, ['A'])), 1)
        rows = cov_doc.clauses(s, 'A')
        self.assertTrue(any(r['covenant_id'] == 'LEV' and r['state'] == 'stale' for r in rows))

    def test_clause_identity_is_not_the_list_position(self):
        s = fresh()
        i = idx(s)
        cov_doc.adopt(s, 'A', i, 'max_net_leverage', 'LEV', WHO)
        p = s.documents['A']['provisions']
        p.insert(0, copy.deepcopy(p[0]))                             # positions shift
        self.assertEqual(cov_doc.source_problems(s, ['A']), [])      # identity still found
        self.assertEqual(next(c for c in cov_doc.clauses(s, 'A')
                              if c['covenant_id'] == 'LEV')['state'], 'partial')

    def test_replacing_the_document_withdraws_confirmation_and_makes_results_stale(self):
        s = fresh()
        s.ingest('B', 'sheet_B.txt', TEXT.replace('5.50x', '5.25x').encode(), EX)
        cov_doc.adopt(s, 'A', idx(s), 'max_net_leverage', 'LEV', WHO, '2027-06-30')
        s.cov.package('A')['confirmation'] = dict(by=WHO, digest=s.cov.digest('A'))
        self.assertTrue(s.cov.is_confirmed('A'))
        s.ingest('A', 'sheet_A2.txt', TEXT.replace('5.50x', '4.75x').encode(), EX)
        self.assertFalse(s.cov.is_confirmed('A'))
        row = next(c for c in cov_doc.clauses(s, 'A') if c['covenant_id'] == 'LEV')
        self.assertEqual(row['state'], 'stale')


class TestClauseStatesFromVerifiedReport(unittest.TestCase):
    def test_adopted_clause_state_follows_the_current_verified_run(self):
        s = WorkspaceSession()
        s.load_covenant_example()
        s.settings.update(path_count=24)
        # a document is present but the covenants are the example's own (no provenance):
        s.ingest('A', 'sheet_A.txt', TEXT.encode(), EX)
        rows = [r for r in cov_doc.clauses(s, 'A') if r['field'] == 'leverage_covenant']
        self.assertEqual(rows[0]['state'], 'unconfirmed')            # not adopted: nothing implied


if __name__ == '__main__':
    unittest.main()
