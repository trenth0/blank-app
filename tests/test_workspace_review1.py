"""Analyst workspace V0.1 - ChatGPT review correction cycle 1 (WS-R01, WS-R02, WS-R03).

WS-R01  document identity, confirmation state and result invalidation
WS-R02  portable partial-coverage disclosure, immutable run snapshots, privacy-safe exports
WS-R03  field reconciliation, strict normalization, explicit acceptance of derived timing

Synthetic documents only; the live provider is a labelled MOCK."""
import copy
import json
import unittest
from pathlib import Path

from workspace import deals, export, redaction
from workspace.extraction import mapping, provider
from workspace.extraction.documents import from_pasted_text
from workspace.state import DocumentError, WorkspaceSession

SHEETS = Path(__file__).resolve().parent.parent / 'examples' / 'deal_sheets'
TEXT_A = (SHEETS / 'deal_sheet_A.txt').read_text()
EX = provider.OfflineDeterministicExtractor()
WHO = 'test analyst'


def fresh(text_b=None, paths=20):
    """Session with both sample sheets read (text) but nothing reviewed yet."""
    s = WorkspaceSession()
    s.settings.update(path_count=paths, bootstrap_resamples=200)
    s.ingest('A', 'deal_sheet_A.txt', TEXT_A.encode(), EX)
    s.ingest('B', 'deal_sheet_B.txt', (text_b or _text_b()).encode(), EX)
    return s


def _text_b():
    t = TEXT_A
    t = t.replace('Commitment: USD 25.0 million', 'Commitment: USD 40.0 million', 1)
    return t.replace('Ratio of 5.50x', 'Ratio of 6.00x')


def reviewed(s, who=WHO):
    for sd in 'AB':
        mapping.confirm_unambiguous(s.documents[sd]['provisions'], who)
        for p in s.documents[sd]['provisions']:
            if p['state'] == 'ambiguous' and p['field'] == 'commitment_fee':
                mapping.supply(p, 0.00375, who)
    return s


def approved(s, who=WHO):
    """Review, apply and give every explicit approval (the full analyst path)."""
    reviewed(s, who)
    s.apply_documents()
    for d in (s.deal_a, s.deal_b):
        d['structure']['maturity_shortfall_treatment'] = 'all_or_nothing'
    s.conventions = {k: dict(v, accepted_by=who, reason='reviewed')
                     for k, v in deals.synthetic_conventions().items()}
    s.confirm_forecast(who)
    s.accept_timing('A', who)
    s.accept_timing('B', who)
    s.acknowledgements['unexecuted_provisions'] = True
    return s


def blocked(prep):
    return [c['item'] for c in prep.checklist if c['status'] == 'blocked']


class TestWSR01DocumentLifecycle(unittest.TestCase):
    def test_full_approved_path_is_ready_and_current(self):
        s = approved(fresh())
        _, r = s.execute()
        self.assertIsNotNone(r)
        self.assertEqual(s.result_status()[0], 'current')
        self.assertEqual(s.binding()['documents']['A']['status'], 'applied')

    def test_replacing_a_confirmed_upload_withdraws_the_deal_and_the_result(self):
        s = approved(fresh())
        s.execute()
        s.ingest('B', 'other.txt', _text_b().replace('6.00x', '5.00x').encode(), EX)
        self.assertEqual(s.result_status()[0], 'stale')
        self.assertEqual(s.deal_b['facilities'], [])          # old executable deal is gone
        self.assertEqual(s.document_status('B')[0], 'unapplied')
        self.assertFalse(s.prepare().ready)
        self.assertFalse(s.acknowledgements['unexecuted_provisions'])   # approvals reset
        self.assertNotIn('B', s.timing_acceptance)
        self.assertEqual(s.resolutions, {})

    def test_editing_a_confirmed_extraction_invalidates_the_result(self):
        s = approved(fresh())
        s.execute()
        p = next(x for x in s.documents['B']['provisions']
                 if x['field'] == 'cash_spread' and x['facility'] == 'second_lien_tl')
        mapping.correct(p, 0.09, WHO)
        self.assertEqual(s.result_status()[0], 'stale')
        self.assertEqual(s.document_status('B')[0], 'changed')
        self.assertIn('Deal sheet B: reviewed terms applied and current', blocked(s.prepare()))
        s.apply_documents()                                    # re-apply: new mapping...
        self.assertEqual(s.document_status('B')[0], 'applied')
        self.assertFalse(s.forecast_is_confirmed())            # ...and approvals are asked again
        self.assertFalse(s.timing_is_accepted('B'))

    def test_failed_single_sided_and_rejected_extractions_cannot_be_applied(self):
        s = WorkspaceSession()
        s.ingest('A', 'a.txt', TEXT_A.encode(), EX)
        with self.assertRaises(DocumentError):                 # only one side
            s.apply_documents()
        s.ingest('B', 'broken.pdf', b'%PDF-1.4 broken', EX)    # failed extraction
        with self.assertRaises(DocumentError):
            s.apply_documents()
        # a live response with one rejected item: blocked until the analyst reviews it
        d = from_pasted_text(TEXT_A, 'b.txt')
        mock = json.dumps({'provisions': [
            {'field': 'cash_spread', 'facility': 'first_lien_tl', 'value': 9.9,
             'state': 'extracted', 'location': 'line 1', 'original_text': 'x',
             'confidence': None, 'ambiguity': None}]})
        ex = provider.LiveLLMExtractor('anthropic', 'm', 'k', transport=provider.MockTransport(mock))
        auth = provider.Authorization('anthropic', 'm', d.sha256, WHO, True)
        s.ingest('B', 'b.txt', TEXT_A.encode(), ex, auth)
        self.assertEqual(len(s.documents['B']['rejected']), 1)
        with self.assertRaises(DocumentError):
            s.apply_documents()
        s.acknowledge_rejected('B', WHO)
        self.assertNotEqual(s.document_status('B')[0], 'error')

    def test_identity_must_be_confirmed_not_merely_proposed(self):
        s = fresh()
        for sd in 'AB':                                       # confirm terms but NOT identity
            for p in s.documents[sd]['provisions']:
                if p['support'] == 'executable' and p['state'] in ('extracted',
                                                                    'explicitly_absent'):
                    mapping.confirm(p, WHO)
        s.apply_documents()
        s.confirm_forecast(WHO)
        checks = {c['check']: c for c in s.context()['document_checks']}
        self.assertEqual(checks['same borrower']['status'], 'blocked')
        self.assertIn('must be confirmed', checks['same borrower']['detail'])
        self.assertIn('Documents: same borrower', blocked(s.prepare()))

    def test_missing_identity_needs_an_analyst_supplied_value(self):
        no_borrower = '\n'.join(l for l in TEXT_A.splitlines() if not l.startswith('Borrower:'))
        s = fresh(text_b=no_borrower)
        approved(s)
        self.assertIn('Documents: same borrower', blocked(s.prepare()))
        b = next(p for p in s.documents['B']['provisions'] if p['field'] == 'borrower')
        self.assertEqual(b['state'], 'not_found')
        mapping.supply(b, 'Illustrative Software Co. (synthetic data)', WHO)
        self.assertNotIn('Documents: same borrower', blocked(s.prepare()))

    def test_different_borrower_or_forecast_cannot_be_paired(self):
        s = approved(fresh(text_b=_text_b().replace('Illustrative Software Co.', 'Other Inc.')))
        self.assertIn('Documents: same borrower', blocked(s.prepare()))
        s = approved(fresh())
        s.forecast['borrower'] = 'Someone Else Ltd'            # forecast of another borrower
        self.assertFalse(s.forecast_is_confirmed())            # edit withdraws the confirmation
        self.assertIn('Documents: forecast borrower = document borrower', blocked(s.prepare()))
        s.forecast['borrower'] = ''                            # the forecast itself is incomplete
        from workspace.forecast import ForecastError
        with self.assertRaises(ForecastError):
            s.prepare()

    def test_synthetic_forecast_is_never_silently_reused_for_documents(self):
        s = reviewed(fresh())
        s.apply_documents()
        self.assertEqual(s.input_mode, 'document')
        self.assertFalse(s.forecast_is_confirmed())
        self.assertIn('Shared economic forecast confirmed', blocked(s.prepare()))

    def test_manual_changes_after_mapping_are_recorded_as_overrides(self):
        s = approved(fresh())
        k0 = s.current_key()
        s.deal_a['facilities'][0]['commitment'] = 31.0
        self.assertEqual([o['field'] for o in s.overrides('A')][:1],
                         ['facility revolver / commitment'])
        self.assertNotEqual(s.current_key(), k0)
        self.assertEqual(s.binding()['documents']['A']['overrides'][0]['current'], 31.0)

    def test_restore_into_a_used_session_replaces_everything_atomically(self):
        a = approved(fresh())
        bundle = json.loads(json.dumps(export.analysis_bundle(a)))
        used = approved(fresh(text_b=_text_b().replace('2.50%', '2.00%')))
        used.execute()
        export.restore_inputs(used, bundle)
        self.assertIsNone(used.run)
        self.assertIsNone(used.paths)
        self.assertEqual(used.current_key(), a.current_key())
        self.assertEqual(used.document_status('A')[0], 'applied')
        self.assertEqual(used.document_objects, {})            # no raw documents restored
        # compatibility is still enforced on a restored document-mode analysis
        self.assertEqual(len(used.prepare().checklist), len(a.prepare().checklist))
        used.forecast['borrower'] = 'Other'
        self.assertIn('Documents: forecast borrower = document borrower', blocked(used.prepare()))

    def test_tampered_or_incomplete_bundle_restores_nothing(self):
        a = approved(fresh())
        bundle = json.loads(json.dumps(export.analysis_bundle(a)))
        bundle['inputs']['deal_b']['facilities'][0]['commitment'] = 99.0
        other = approved(fresh())
        before = other.current_key()
        with self.assertRaises(ValueError):
            export.restore_inputs(other, bundle)
        self.assertEqual(other.current_key(), before)           # untouched
        for bad in ({}, {'format': 'nope'}, {'format': export.ANALYSIS_FORMAT}):
            with self.assertRaises(ValueError):
                export.restore_inputs(other, bad)
        self.assertEqual(other.current_key(), before)


class TestWSR02Coverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = approved(fresh())
        _, cls.r = cls.s.execute()

    def test_run_carries_the_coverage_envelope_for_both_deals(self):
        c = self.r.coverage
        self.assertEqual(c['scope'], 'executed_financing_provisions_only')
        self.assertGreater(c['omitted_count'], 0)
        self.assertTrue(c['omitted_acknowledged'])
        self.assertEqual({x['deal'] for x in c['omitted_provisions']}, {'A', 'B'})
        self.assertFalse(c['synthetic_data_only'])
        self.assertIn('NOT executed', c['statement'])
        self.assertIn('workspace_coverage', self.r.identities())
        # the backend's own (hashed) scope is not altered
        self.assertEqual(c['backend_evaluation_scope']['deal_a'][0], 'all_contract_terms_executed')

    def test_every_download_carries_scope_status_and_run(self):
        b = export.run_bundle(self.s, attribution=None)
        self.assertEqual(b['envelope']['scope'], 'executed_financing_provisions_only')
        self.assertEqual(b['envelope']['result_status'], 'current')
        self.assertEqual(b['coverage']['omitted_count'], self.r.coverage['omitted_count'])
        self.assertFalse(b['envelope']['synthetic_data_only'])
        from workspace import report
        for text in (export.summary_csv(self.s, report.summary_rows(self.r)),
                     export.outcomes_csv(self.s)):
            head = text.splitlines()[0].split(',')
            self.assertEqual(head[:5], ['workspace', 'run_id', 'result_status', 'scope',
                                        'data_origin'])
            self.assertIn('current', text.splitlines()[1])
        from workspace import service
        au = export.audit_record(self.s, service.audit(self.r, self.r.os_a.path_ids[0]))
        self.assertEqual(au['envelope']['run_id'], self.r.key[:16])
        self.assertIn('NOT executed', au['coverage']['statement'])
        att = export.attribution_record(self.s, dict(status='x'))
        self.assertIn('EXECUTED financing provisions only', att['attribution_label'])

    def test_omitted_provision_differences_are_reported_and_never_attributed(self):
        diffs = self.r.coverage['omitted_differences']
        self.assertTrue(any(d['provision'] == 'leverage_covenant' for d in diffs))
        self.assertIn('NOT part of the comparison', self.r.coverage['omitted_difference_note'])

    def test_stale_results_are_never_exported_as_current(self):
        s = approved(fresh())
        _, r = s.execute()
        s.deal_b['facilities'][0]['commitment'] = 33.0
        self.assertEqual(s.result_status()[0], 'stale')
        from workspace import report
        with self.assertRaises(export.ExportRefused):
            export.run_bundle(s)
        with self.assertRaises(export.ExportRefused):
            export.summary_csv(s, report.summary_rows(r))
        with self.assertRaises(export.ExportRefused):
            export.outcomes_csv(s)
        self.assertIn('inputs', export.analysis_bundle(s))      # inputs can always be saved
        # the run's own snapshot is immutable: unaffected by the later edit
        self.assertEqual(r.inputs['deal_b']['facilities'][0]['commitment'], 40.0)

    def test_run_bundle_reproduces_the_run_after_restore(self):
        b = json.loads(json.dumps(export.run_bundle(self.s)))
        fresh_s = WorkspaceSession()
        export.restore_inputs(fresh_s, b)
        self.assertEqual(fresh_s.current_key(), self.r.key)
        _, r2 = fresh_s.execute()
        self.assertEqual(r2.os_a.fingerprint, b['identities']['outcome_sets']['deal_a'])
        self.assertEqual(r2.os_b.fingerprint, b['identities']['outcome_sets']['deal_b'])
        self.assertEqual(r2.identities()['workspace_coverage'],
                         b['identities']['workspace_coverage'])

    def test_clause_text_is_redacted_by_default_and_identity_is_unchanged(self):
        covenant = next(x for x in self.s.deal_a['information_only']
                        if x['provision'] == 'leverage_covenant')['text']
        redacted = json.dumps(export.run_bundle(self.s))
        self.assertNotIn(covenant, redacted)
        self.assertIn('[redacted:', redacted)
        explicit = json.dumps(export.run_bundle(self.s, include_excerpts=True))
        self.assertIn(covenant, explicit)
        # restoring the REDACTED file reproduces the same identity
        s2 = WorkspaceSession()
        export.restore_inputs(s2, json.loads(redacted))
        self.assertEqual(s2.current_key(), self.r.key)
        self.assertTrue(redaction.is_redacted(s2.deal_a['information_only'][0]['text']))
        self.assertIn('REDACTED', export.run_bundle(self.s)['privacy']
                      ['source_excerpts_and_clause_text'])

    def test_csv_is_safe_against_formula_injection_and_keeps_negative_numbers(self):
        self.assertEqual(export.safe_cell('=HYPERLINK("x")'), "'=HYPERLINK(\"x\")")
        self.assertEqual(export.safe_cell('@cmd'), "'@cmd")
        self.assertEqual(export.safe_cell('+1+1'), "'+1+1")
        self.assertEqual(export.safe_cell('+1.5'), '+1.5')                       # numeric text
        self.assertEqual(export.safe_cell('-0.25'), '-0.25')
        self.assertEqual(export.safe_cell(-0.25), -0.25)
        self.assertEqual(export.safe_cell('-evil'), "'-evil")

    def test_synthetic_example_is_labelled_synthetic_documents_are_not(self):
        s = WorkspaceSession()
        s.settings.update(path_count=20, bootstrap_resamples=200)
        _, r = s.execute()
        self.assertTrue(r.coverage['synthetic_data_only'])
        self.assertIn('synthetic example', r.coverage['data_origin'])
        self.assertFalse(self.r.coverage['synthetic_data_only'])
        self.assertIn('not verified', self.r.coverage['data_origin'])


# ====================================================================== WS-R03
def prov(s, side, field, fid=None):
    return [p for p in s.documents[side]['provisions']
            if p['field'] == field and p['facility'] == fid]


DUP_TEXT = TEXT_A.replace(
    'Maturity: 5 years after the Closing Date',
    'Maturity: 5 years after the Closing Date\nMaturity: 4 years after the Closing Date', 1)


class TestWSR03Reconciliation(unittest.TestCase):
    def test_conflicting_sources_stay_visible_until_explicitly_resolved(self):
        s = WorkspaceSession()
        s.ingest('A', 'a.txt', DUP_TEXT.encode(), EX)
        s.ingest('B', 'b.txt', TEXT_A.encode(), EX)
        ps = prov(s, 'A', 'maturity_years', 'revolver')
        self.assertEqual(len(ps), 2)                                   # both kept, both cited
        self.assertTrue(all(p['state'] == 'conflicting' for p in ps))
        self.assertEqual({p['location'] for p in ps}.__len__(), 2)
        self.assertEqual(s.document_status('A')[0], 'unresolved')
        mapping.supply(ps[0], 5, WHO)           # supplying ONE row must not hide the other
        self.assertEqual(s.document_status('A')[0], 'unresolved')
        with self.assertRaises(DocumentError):
            reviewed(s) and s.apply_documents()
        kept = mapping.resolve(s.documents['A']['provisions'], 'maturity_years', 'revolver',
                               s.documents['A']['provisions'].index(ps[0]), WHO, value=5)
        self.assertEqual(kept['value'], 5)
        self.assertEqual(ps[1]['confirmation'], 'superseded')           # citation retained
        self.assertIn('superseded by', ps[1]['note'])
        self.assertEqual(s.document_status('A')[0], 'unapplied')
        s.apply_documents()
        self.assertEqual(next(f for f in s.deal_a['facilities'] if f['id'] == 'revolver')
                         ['maturity_years'], 5)

    def test_resolution_needs_a_name_a_value_and_a_live_source(self):
        s = WorkspaceSession()
        s.ingest('A', 'a.txt', DUP_TEXT.encode(), EX)
        pv = s.documents['A']['provisions']
        i = pv.index(prov(s, 'A', 'maturity_years', 'revolver')[0])
        with self.assertRaises(schema_error()):
            mapping.resolve(pv, 'maturity_years', 'revolver', i, '')
        with self.assertRaises(schema_error()):                         # no usable value
            mapping.resolve(pv, 'maturity_years', 'revolver', i, WHO)
        with self.assertRaises(schema_error()):
            mapping.resolve(pv, 'maturity_years', 'revolver', 0, WHO, value=5)   # other field

    def test_agreeing_duplicates_map_and_keep_every_citation(self):
        agree = TEXT_A.replace('Maturity: 5 years after the Closing Date',
                               'Maturity: 5 years after the Closing Date\n'
                               'Maturity: 5 years after the Closing Date', 1)
        s = WorkspaceSession()
        s.ingest('A', 'a.txt', agree.encode(), EX)
        s.ingest('B', 'b.txt', TEXT_A.encode(), EX)
        d = [x for x in mapping.duplicates(s.documents['A']['provisions'])
             if x['field'] == 'maturity_years'][0]
        self.assertTrue(d['agreed'])
        self.assertEqual(len(d['sources']), 2)
        reviewed(s)
        s.apply_documents()
        rep = [r for r in s.documents['A']['mapping_report'] if r['field'] == 'maturity_years'
               and r['facility'] == 'revolver'][0]
        self.assertTrue(rep['mapped'])
        self.assertEqual(len(rep['sources']), 2)

    def test_unrecognized_numeric_lines_are_visible_and_disclosed(self):
        extra = TEXT_A + '\nThe borrower may prepay at 101 during the first year.\n'
        s = fresh(text_b=extra)
        un = s.documents['B']['unrecognized']
        self.assertTrue(any('101' in u['text'] for u in un))
        self.assertEqual(s.uninterpreted('B'), 1)
        approved(s)
        prep = s.prepare()
        self.assertTrue(any('numeric line interpreted' in c['item'] and c['status'] == 'warning'
                            for c in prep.checklist))
        _, r = s.execute()
        self.assertEqual(r.coverage['uninterpreted_document_lines'], {'A': 0, 'B': 1})


def schema_error():
    from workspace.extraction.schema import ExtractionSchemaError
    return ExtractionSchemaError


class TestWSR03LiveProviderStrictness(unittest.TestCase):
    def run_mock(self, items, stop=None):
        d = from_pasted_text(TEXT_A, 'a.txt')
        line = next(x for x in d.segments if x.text.startswith('Interest Rate: Term SOFR + 4.50%'))
        body = json.dumps({'provisions': [dict(
            {'field': 'cash_spread', 'facility': 'first_lien_tl', 'value': 0.045,
             'state': 'extracted', 'location': line.location, 'original_text': line.text,
             'confidence': 0.9, 'ambiguity': None}, **i) for i in items]}, allow_nan=True)

        def transport(url, headers, payload):
            r = dict(content=[dict(type='text', text=body)])
            if stop:
                r['stop_reason'] = stop
            return r
        ex = provider.LiveLLMExtractor('anthropic', 'm', 'k', transport=transport)
        return ex.extract(d, provider.Authorization('anthropic', 'm', d.sha256, WHO, True))

    def test_truncated_responses_are_refused_not_treated_as_complete(self):
        with self.assertRaises(provider.ExtractionError):
            self.run_mock([{}], stop='max_tokens')
        self.assertEqual(len(self.run_mock([{}], stop='end_turn')['provisions']), 1)

    def test_short_responses_report_what_they_never_mentioned(self):
        res = self.run_mock([{}])
        self.assertTrue(res['omitted'])
        self.assertIn(dict(facility='first_lien_tl', field='type'),
                      [o for o in res['omitted']])

    def test_strict_types_no_coercion_no_non_finite_numbers(self):
        for bad in (float('nan'), float('inf'), True, '0.045', [0.045], -0.1, 2.0):
            res = self.run_mock([{'value': bad}])
            self.assertEqual(len(res['provisions']), 0, repr(bad))
            self.assertEqual(len(res['rejected']), 1, repr(bad))
        res = self.run_mock([{'field': 'maturity_years', 'value': 5.5, 'location':
                              'line 1', 'original_text': 'x'}])
        self.assertEqual(len(res['provisions']), 0)
        for bad in (True, 'yes', 1):
            res = self.run_mock([{'field': 'sweep_eligible', 'value': bad}])
            self.assertEqual(len(res['provisions']), 1 if bad is True else 0)
        for key in ('facility', 'location', 'original_text'):
            res = self.run_mock([{key: 7}])
            self.assertEqual(len(res['rejected']), 1, key)

    def test_duplicate_live_items_are_kept_for_reconciliation(self):
        res = self.run_mock([{}, {'value': 0.05}])
        self.assertEqual(len(res['provisions']), 2)
        self.assertEqual(len(mapping.duplicates(res['provisions'])), 1)
        self.assertFalse(mapping.duplicates(res['provisions'])[0]['agreed'])


class TestWSR03NormalizationAndImports(unittest.TestCase):
    def fin(self, **edits):
        d = deals.synthetic_deal_a()
        for k, v in edits.items():
            d['facilities'][1][k] = v
        return deals.financing(d)

    def test_no_truthiness_truncation_or_non_finite_coercion(self):
        self.assertEqual(self.fin()['facilities'][1]['sweep_eligible'], True)
        for field, bad in (('sweep_eligible', 'false'), ('sweep_eligible', 0),
                           ('sweep_eligible', 'no'), ('maturity_years', 1.9),
                           ('maturity_years', '6'), ('repayment_priority', True),
                           ('cash_spread', float('nan')), ('cash_spread', float('inf')),
                           ('cash_spread', '0.045'), ('opening_principal', True)):
            with self.assertRaises(deals.DealError, msg=f'{field}={bad!r}'):
                self.fin(**{field: bad})
        self.assertEqual(self.fin(maturity_years=6.0)['facilities'][1]['maturity_year'], 6)

    def test_imported_workspace_json_is_validated_before_any_conversion(self):
        good = deals.export_deal(deals.synthetic_deal_a())
        deals.deal_from_json(copy.deepcopy(good), 'b', 'B', 5)
        for edit in (lambda d: d['facilities'][0].update(sweep_eligible='false'),
                     lambda d: d['facilities'][0].update(maturity_years=1.9),
                     lambda d: d['facilities'][0].update(surprise=1),
                     lambda d: d['structure'].update(sweep_pct='half'),
                     lambda d: d['timing'].update(reporting_lag_days=-1),
                     lambda d: d.pop('structure')):
            bad = copy.deepcopy(good)
            edit(bad['deal'])
            with self.assertRaises(deals.DealError):
                deals.deal_from_json(bad, 'b', 'B', 5)


class TestWSR03DerivedTiming(unittest.TestCase):
    def test_derived_terms_are_listed_and_need_explicit_acceptance(self):
        rows = deals.derived_timing_terms(deals.synthetic_deal_a(), '2027-01-01')
        text = json.dumps(rows)
        for needle in ('in advance, no lookback', 'unadjusted', 'closing-date anniversary',
                       'PIK capitalization', 'same as interest', 'Commitment-fee'):
            self.assertIn(needle, text)
        s = reviewed(fresh())
        s.apply_documents()
        for d in (s.deal_a, s.deal_b):
            d['structure']['maturity_shortfall_treatment'] = 'all_or_nothing'
        s.conventions = {k: dict(v, accepted_by=WHO, reason='r')
                         for k, v in deals.synthetic_conventions().items()}
        s.confirm_forecast(WHO)
        s.acknowledgements['unexecuted_provisions'] = True
        self.assertEqual(blocked(s.prepare()), ['Deal A: derived timing terms accepted',
                                                'Deal B: derived timing terms accepted'])
        s.accept_timing('A', WHO)
        s.accept_timing('B', WHO)
        self.assertEqual(blocked(s.prepare()), [])
        s.deal_b['facilities'][0]['interest_frequency_months'] = 6      # timing basis changes
        self.assertFalse(s.timing_is_accepted('B'))
        self.assertTrue(s.timing_is_accepted('A'))
        self.assertIn('Deal B: derived timing terms accepted', blocked(s.prepare()))
        with self.assertRaises(DocumentError):
            s.accept_timing('B', '  ')

    def test_synthetic_example_labelled_terms_need_no_acceptance(self):
        s = WorkspaceSession()
        self.assertTrue(s.timing_is_accepted('A'))
        self.assertEqual(blocked(s.prepare()), [])

    def test_leap_day_closing_is_refused_not_guessed(self):
        with self.assertRaises(deals.DealError) as e:
            deals.maturity_date('2028-02-29', 5)
        self.assertIn('ambiguous', str(e.exception))
        self.assertEqual(deals.maturity_date('2027-01-01', 5), '2032-01-01')
        for bad in (0, 2.5, '5', True):
            with self.assertRaises(deals.DealError):
                deals.maturity_date('2027-01-01', bad)
        rows = deals.derived_timing_terms(deals.synthetic_deal_a(), '2028-02-29')
        self.assertTrue(any(str(r['value']).startswith('REFUSED') for r in rows))

    def test_an_explicit_maturity_date_is_never_silently_replaced(self):
        base = TEXT_A.replace('Maturity: 5 years after the Closing Date',
                              'Maturity: 5 years after the Closing Date (31 December 2031)', 1)
        s = reviewed(fresh(text_b=base))
        s.apply_documents()
        rep = [r for r in s.documents['B']['mapping_report'] if r['field'] == 'maturity_years'
               and r['facility'] == 'revolver'][0]
        self.assertFalse(rep['mapped'])
        self.assertIn('incompatible', rep['reason'])
        self.assertIn('2031-12-31', rep['reason'])
        self.assertIn('2032-01-01', rep['reason'])
        ok = TEXT_A.replace('Maturity: 5 years after the Closing Date',
                            'Maturity: 5 years after the Closing Date (1 January 2032)', 1)
        s = reviewed(fresh(text_b=ok))
        s.apply_documents()
        rep = [r for r in s.documents['B']['mapping_report'] if r['field'] == 'maturity_years'
               and r['facility'] == 'revolver'][0]
        self.assertTrue(rep['mapped'])

    def test_fractional_tenor_is_ambiguous_not_truncated(self):
        frac = TEXT_A.replace('Maturity: 5 years after the Closing Date',
                              'Maturity: 5.5 years after the Closing Date', 1)
        s = fresh(text_b=frac)
        p = prov(s, 'B', 'maturity_years', 'revolver')[0]
        self.assertEqual((p['state'], p['value']), ('ambiguous', None))


if __name__ == '__main__':
    unittest.main()
