"""CV11 W6: source-confirmed covenant mapping with clause-level provenance (offline only)."""
import unittest
from pathlib import Path

from workspace import cov_doc
from workspace import covenants as cv
from workspace.extraction import provider
from workspace.state import WorkspaceSession

SHEETS = Path(__file__).resolve().parent.parent / 'examples' / 'deal_sheets'
TEXT = (SHEETS / 'deal_sheet_A.txt').read_text()
EX = provider.OfflineDeterministicExtractor()
WHO = 'analyst'


def fresh():
    s = WorkspaceSession()
    s.ingest('A', 'sheet_A.txt', TEXT.encode(), EX)
    s.ingest('B', 'sheet_B.txt', TEXT.replace('5.50x', '5.25x').encode(), EX)
    return s


def lev_index(s, side='A'):
    return next(c['index'] for c in cov_doc.clauses(s, side) if c['field'] == 'leverage_covenant')


class TestThresholdProposal(unittest.TestCase):
    def test_unambiguous_clause_proposes_threshold_and_direction_only(self):
        p = cov_doc.propose_threshold('Maximum Total Net Leverage Ratio of 5.50x, tested quarterly')
        self.assertEqual((p['status'], p['value'], p['direction']), ('proposed', 5.5, 'maximum'))
        self.assertNotIn('numerator', p)

    def test_ambiguous_wording_proposes_nothing(self):
        for t in ('Leverage not to exceed 5.50x stepping down to 5.00x',
                  'Total leverage ratio of 5.50x', 'ratio of at least 1.0x and at most 4.0x',
                  'leverage covenant (see schedule)'):
            self.assertEqual(cov_doc.propose_threshold(t)['status'], 'ambiguous', t)

    def test_years_are_not_thresholds(self):
        p = cov_doc.propose_threshold('Minimum liquidity of 10 million from 2028')
        self.assertEqual(p['value'], 10.0)


class TestClauseMapping(unittest.TestCase):
    def test_clauses_start_unconfirmed_or_consequence_and_nothing_is_inferred(self):
        s = fresh()
        rows = {c['field']: c for c in cov_doc.clauses(s, 'A')}
        self.assertEqual(rows['leverage_covenant']['state'], 'unconfirmed')
        self.assertEqual(rows['cure_provision']['state'], 'consequence_not_executed')
        self.assertEqual(rows['revolver_usage_restriction']['state'], 'consequence_not_executed')
        self.assertTrue(rows['leverage_covenant']['wording'].startswith('Financial Covenant'))
        self.assertEqual(rows['leverage_covenant']['location'], 'line 68')
        self.assertFalse(s.cov.has_covenants('A'))

    def test_partial_adoption_is_never_shown_as_implemented(self):
        s = fresh()
        i = lev_index(s)
        cov_doc.adopt(s, 'A', i, 'max_net_leverage', 'LEV', WHO)
        row = next(c for c in cov_doc.clauses(s, 'A') if c['index'] == i)
        self.assertEqual(row['state'], 'partial')
        self.assertTrue(cv.missing_fields(s.cov.covenant('A', 'LEV')))
        self.assertEqual(cv.check(s.cov, 'A', s.deal('A'))['state'], 'missing')
        pv = s.cov.package('A')['meta']['LEV']['provenance']
        self.assertEqual((pv['normalized_value'], pv['direction'], pv['state']),
                         (5.5, 'maximum', 'current'))
        self.assertEqual(pv['document_sha256'], s.documents['A']['document_meta']['sha256'])
        self.assertIn('not read from the document', pv['definition'])

    def test_full_adoption_with_stated_first_test_date_has_threshold_not_definition_dates(self):
        s = fresh()
        cov_doc.adopt(s, 'A', lev_index(s), 'max_net_leverage', 'LEV', WHO,
                      first_test_date='2027-06-30')
        c = s.cov.covenant('A', 'LEV')
        self.assertEqual(c['threshold']['schedule'], [{'from': '2027-06-30', 'value': 5.5}])
        self.assertEqual(c['operator'], '<=')
        missing = cv.missing_fields(c)
        self.assertTrue(missing, 'breach, notice and grace terms are still the analyst\'s')

    def test_wrong_direction_preset_is_refused(self):
        s = fresh()
        with self.assertRaises(cv.CovenantInputError):
            cov_doc.adopt(s, 'A', lev_index(s), 'min_interest_coverage', 'X', WHO)
        with self.assertRaises(cv.CovenantInputError):
            cov_doc.adopt(s, 'A', lev_index(s), 'max_net_leverage', 'X', '')
        cure = next(c['index'] for c in cov_doc.clauses(s, 'A') if c['field'] == 'cure_provision')
        with self.assertRaises(cv.CovenantInputError):
            cov_doc.adopt(s, 'A', cure, 'max_net_leverage', 'X', WHO)

    def test_retained_as_unsupported_is_confirmed_but_not_executed(self):
        s = fresh()
        i = lev_index(s)
        cov_doc.retain_unsupported(s, 'A', i, 'definition requires a carve-out schedule', WHO)
        row = next(c for c in cov_doc.clauses(s, 'A') if c['index'] == i)
        self.assertEqual(row['state'], 'confirmed_unsupported')
        self.assertIn('carve-out', row['detail'])
        states = {r['status'] for r in cov_doc.coverage_rows(s, 'A')}
        self.assertIn('confirmed_unsupported', states)
        self.assertIn('consequence_not_executed', states)
        with self.assertRaises(cv.CovenantInputError):
            cov_doc.retain_unsupported(s, 'A', i, '', WHO)

    def test_ambiguous_clause_state(self):
        s = fresh()
        i = lev_index(s)
        s.documents['A']['provisions'][i]['original_text'] = 'Leverage 5.50x or 6.00x'
        self.assertEqual(next(c for c in cov_doc.clauses(s, 'A') if c['index'] == i)['state'],
                         'ambiguous')

    def test_provenance_is_part_of_the_confirmed_package_identity(self):
        s = fresh()
        cov_doc.adopt(s, 'A', lev_index(s), 'max_net_leverage', 'LEV', WHO,
                      first_test_date='2027-06-30')
        d1 = s.cov.digest('A')
        s.cov.package('A')['meta']['LEV']['provenance']['location'] = 'line 1'
        self.assertNotEqual(s.cov.digest('A'), d1)


class TestChangingDocuments(unittest.TestCase):
    def setUp(self):
        self.s = fresh()
        cov_doc.adopt(self.s, 'A', lev_index(self.s), 'max_net_leverage', 'LEV', WHO,
                      first_test_date='2027-06-30')
        self.s.cov.package('A')['confirmation'] = dict(by=WHO, digest=self.s.cov.digest('A'))

    def test_same_document_again_keeps_the_provenance(self):
        self.assertTrue(self.s.cov.is_confirmed('A'))
        self.s.ingest('A', 'sheet_A.txt', TEXT.encode(), EX)
        self.assertEqual(self.s.cov.package('A')['meta']['LEV']['provenance']['state'],
                         'current')
        self.assertTrue(self.s.cov.is_confirmed('A'))

    def test_changed_document_withdraws_confirmation_and_marks_provenance(self):
        self.s.ingest('A', 'sheet_A2.txt', TEXT.replace('5.50x', '5.75x').encode(), EX)
        self.assertFalse(self.s.cov.is_confirmed('A'))
        self.assertEqual(self.s.cov.package('A')['meta']['LEV']['provenance']['state'],
                         'source_changed')
        row = next(c for c in cov_doc.clauses(self.s, 'A') if c['covenant_id'] == 'LEV')
        self.assertFalse(row['provenance_current'])
        self.assertNotEqual(row['state'], 'executed_observationally')

    def test_detaching_documents_withdraws_confirmation(self):
        self.s.detach_documents()
        self.assertFalse(self.s.cov.is_confirmed('A'))

    def test_copying_a_to_b_does_not_transplant_provenance_or_confirmation(self):
        self.s.cov.copy_a_to_b()
        meta = self.s.cov.package('B')['meta']['LEV']
        self.assertNotIn('provenance', meta)
        self.assertEqual(meta['copied_from'], 'A')
        self.assertFalse(self.s.cov.is_confirmed('B'))

    def test_retained_clause_from_an_old_document_is_dropped_on_change(self):
        i = lev_index(self.s, 'B')
        cov_doc.retain_unsupported(self.s, 'B', i, 'unsupported definition', WHO)
        self.assertEqual(len(self.s.cov.package('B')['info_only']), 1)
        self.s.ingest('B', 'other.txt', TEXT.replace('5.50x', '6.5x').encode(), EX)
        self.assertEqual(self.s.cov.package('B')['info_only'], [])


if __name__ == '__main__':
    unittest.main()
