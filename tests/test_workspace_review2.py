"""Analyst workspace V0.1 - correction cycle 2 (WS-R02b): coverage and privacy at the
copy / import / restore / export / live-consent boundaries. Synthetic data; mock transport."""
import copy
import json
import unittest

from tests.test_workspace_review1 import (EX, TEXT_A, WHO, _text_b, approved, blocked, fresh,
                                          reviewed)
from workspace import deals, export, redaction
from workspace.extraction import mapping, provider
from workspace.state import WorkspaceSession

SENTINEL = 'ZEBRA-CONFIDENTIAL-SENTINEL-4417'
EXTRA_COV = ('Financial Covenant: Minimum Liquidity of USD 12 million at all times\n'
             'Financial Covenant: Maximum Senior Leverage Ratio of 4.00x, tested quarterly\n'
             'Equity Cure: ' + SENTINEL + ' cure right up to 3 times')


def b_with_unique_covenant():
    t = _text_b().replace('Equity Cure: up to 2 cures over the life of the facilities, '
                          'not consecutive', EXTRA_COV)
    assert SENTINEL in t
    return t


def with_free_text(text):
    return text.replace('Currency: US dollars', f'Side letter: {SENTINEL} fee 1.25 million\n'
                        'Currency: US dollars', 1)


def omitted(s):
    return s.prepare().coverage if False else __import__('workspace.service', fromlist=['x']) \
        .coverage_of(s.prepare())


class TestCopyAndCoverage(unittest.TestCase):
    def test_copy_a_to_b_keeps_bs_own_omitted_provisions_and_acknowledgement(self):
        s = approved(fresh(b_with_unique_covenant()))
        before = omitted(s)
        n_b = [x for x in before['omitted_provisions'] if x['deal'] == 'B']
        n_a = [x for x in before['omitted_provisions'] if x['deal'] == 'A']
        self.assertGreater(len(n_b), len(n_a))                    # B has the extra clauses
        s.copy_a_to_b()
        after = omitted(s)
        self.assertEqual(after['omitted_provisions'], before['omitted_provisions'])
        self.assertEqual(after['omitted_differences'], before['omitted_differences'])
        self.assertTrue(after['omitted_differences'])
        self.assertEqual(s.deal_b['information_only'],
                         s.applied['B']['mapped_deal']['information_only'])
        # the copy is a visible override of the mapping and the acknowledgement still applies
        self.assertGreater(after['document_overrides']['B'], 0)
        s.acknowledgements['unexecuted_provisions'] = False
        self.assertIn('Unsupported provisions disclosed', blocked(s.prepare()))

    def test_document_coverage_is_authoritative_over_the_deal_dictionary(self):
        s = approved(fresh(b_with_unique_covenant()))
        ref = omitted(s)
        s.deal_b['information_only'] = []                         # tamper / edit
        self.assertEqual(omitted(s)['omitted_provisions'], ref['omitted_provisions'])

    def test_distinct_clauses_with_the_same_field_and_facility_are_all_kept(self):
        s = approved(fresh(b_with_unique_covenant()))
        kinds = [(x['provision'], x['facility']) for x in omitted(s)['omitted_provisions']
                 if x['deal'] == 'B']
        dup = {k for k in kinds if kinds.count(k) > 1}
        self.assertTrue(dup, 'two financial covenants / cures must both be listed')
        hashes = [x['text_sha256'] for x in omitted(s)['omitted_provisions'] if x['deal'] == 'B']
        self.assertEqual(len(hashes), len(set(hashes)))

    def test_same_fields_with_different_clause_counts_are_a_difference(self):
        s = approved(fresh(b_with_unique_covenant()))
        diff = {(d['provision'], d['facility']) for d in omitted(s)['omitted_differences']}
        self.assertTrue(any(p in ('cure_provision', 'liquidity_requirement') for p, _ in diff))


class TestManualTransition(unittest.TestCase):
    def test_structured_import_detaches_documents_and_approvals(self):
        s = approved(fresh(b_with_unique_covenant()))
        new = deals.copy_deal(deals.synthetic_deal_a())
        s.import_structured('B', new)
        self.assertEqual(s.input_mode, 'manual')
        self.assertEqual((s.documents, s.applied, s.rejected_ack), ({}, {}, {}))
        self.assertFalse(s.forecast_is_confirmed())
        self.assertFalse(s.timing_is_accepted('A') or s.timing_is_accepted('B'))
        self.assertEqual(s.conventions, {})
        self.assertFalse(s.acknowledgements['unexecuted_provisions'])
        self.assertEqual(s.binding()['documents'], {})
        cov = omitted(s)
        self.assertEqual(cov['input_mode'], 'manual')
        self.assertFalse(any(x['deal'] == 'B' for x in cov['omitted_provisions']))

    def test_no_stale_result_survives_the_transition(self):
        s = approved(fresh())
        s.execute()
        s.import_structured('A', deals.synthetic_deal_a())
        self.assertEqual(s.result_status()[0], 'stale')


class TestRestoreConsistency(unittest.TestCase):
    def bundle(self, s, excerpts=False):
        return json.loads(json.dumps(export.analysis_bundle(s, excerpts)))

    def test_restore_after_copy_keeps_the_same_coverage(self):
        s = approved(fresh(b_with_unique_covenant()))
        s.copy_a_to_b()
        ref = omitted(s)
        r = WorkspaceSession()
        export.restore_inputs(r, self.bundle(s))
        self.assertEqual(omitted(r), ref)

    def test_edited_mapped_deal_is_refused(self):
        s = approved(fresh(b_with_unique_covenant()))
        b = self.bundle(s, True)
        b['documents']['B']['applied']['mapped_deal']['information_only'] = []
        with self.assertRaises(ValueError) as c:
            export.restore_inputs(WorkspaceSession(), b)
        self.assertIn('document B', str(c.exception))

    def test_mapping_of_a_different_document_is_refused(self):
        s = approved(fresh())
        b = self.bundle(s)
        b['documents']['A']['applied']['document_sha256'] = '0' * 64
        with self.assertRaises(ValueError):
            export.restore_inputs(WorkspaceSession(), b)

    def test_failed_restore_leaves_the_session_untouched(self):
        s = approved(fresh())
        key = s.current_key()
        b = self.bundle(s)
        b['documents']['B']['applied']['mapped_deal_digest'] = 'bad'
        with self.assertRaises(ValueError):
            export.restore_inputs(s, b)
        self.assertEqual(s.current_key(), key)


class TestUnrecognizedTextRedaction(unittest.TestCase):
    def session(self):
        s = WorkspaceSession()
        s.settings.update(path_count=20, bootstrap_resamples=200)
        s.ingest('A', 'a.txt', with_free_text(TEXT_A).encode(), EX)
        s.ingest('B', 'b.txt', with_free_text(b_with_unique_covenant()).encode(), EX)
        return approved(s)

    def test_sentinel_is_in_the_unrecognized_record_but_not_in_default_exports(self):
        s = self.session()
        self.assertTrue(any(SENTINEL in u['text'] for u in s.documents['A']['unrecognized']))
        s.execute()
        for blob in (json.dumps(export.analysis_bundle(s)), json.dumps(export.run_bundle(s))):
            self.assertNotIn(SENTINEL, blob)
        self.assertIn(SENTINEL, json.dumps(export.analysis_bundle(s, True)))

    def test_location_hash_and_numeric_flag_survive(self):
        s = self.session()
        u = export.analysis_bundle(s)['documents']['A']['unrecognized']
        row = next(x for x in u if x['has_digit'])
        orig = next(x for x in s.documents['A']['unrecognized'] if SENTINEL in x['text'])
        self.assertEqual((row['location'], row['sha256'], row['characters']),
                         (orig['location'], redaction.sha(orig['text']), len(orig['text'])))
        self.assertTrue(redaction.is_redacted(row['text']))

    def test_restore_from_redacted_export_has_identical_coverage(self):
        s = self.session()
        ref = omitted(s)
        self.assertGreater(s.uninterpreted('A'), 0)
        r = WorkspaceSession()
        export.restore_inputs(r, json.loads(json.dumps(export.analysis_bundle(s))))
        self.assertEqual(r.uninterpreted('A'), s.uninterpreted('A'))
        self.assertEqual(omitted(r), ref)
        self.assertEqual(r.current_key(), s.current_key())

    def test_explicit_opt_in_restores_with_the_same_identity(self):
        s = self.session()
        r = WorkspaceSession()
        export.restore_inputs(r, json.loads(json.dumps(export.analysis_bundle(s, True))))
        self.assertEqual(r.current_key(), s.current_key())
        self.assertTrue(any(SENTINEL in u['text'] for u in r.documents['A']['unrecognized']))

    def test_rejected_reasons_and_live_ambiguity_text_are_redacted_by_default(self):
        s = self.session()
        rec = s.documents['A']
        rec['rejected'] = [dict(index=0, item={'x': 1}, reasons=[f'text {SENTINEL} not found'])]
        rec['method'] = 'live_ai'
        rec['provisions'][0]['ambiguity'] = f'model note {SENTINEL}'
        blob = json.dumps(export.redact_documents(s.document_state(), False))
        self.assertNotIn(SENTINEL, blob)
        self.assertIn(SENTINEL, json.dumps(export.redact_documents(s.document_state(), True)))


class TestLiveConsentBinding(unittest.TestCase):
    A, B = b'document A bytes', b'document B bytes'

    def test_consent_key_is_bound_to_document_provider_and_model(self):
        k = provider.consent_key('A', self.A, 'anthropic', 'm1')
        self.assertNotEqual(k, provider.consent_key('A', self.B, 'anthropic', 'm1'))
        self.assertNotEqual(k, provider.consent_key('A', self.A, 'anthropic', 'm2'))
        self.assertNotEqual(k, provider.consent_key('A', self.A, 'other', 'm1'))
        self.assertEqual(k, provider.consent_key('A', self.A, 'anthropic', 'm1'))

    def test_authorization_needs_tick_and_name_and_names_the_exact_file(self):
        self.assertIsNone(provider.authorization_for(self.A, 'p', 'm', 'who', False))
        self.assertIsNone(provider.authorization_for(self.A, 'p', 'm', '', True))
        a = provider.authorization_for(self.A, 'p', 'm', ' who ', True)
        import hashlib
        self.assertEqual((a.provider, a.model, a.confirmed_by, a.document_sha256),
                         ('p', 'm', 'who', hashlib.sha256(self.A).hexdigest()))

    def test_authorization_for_one_file_cannot_send_another_same_name_file(self):
        from workspace.extraction.documents import from_pasted_text
        d1 = from_pasted_text(TEXT_A, 'deal.txt')
        d2 = from_pasted_text(TEXT_A + '\nExtra: changed', 'deal.txt')       # same name
        auth = provider.authorization_for(TEXT_A.encode(), 'anthropic', 'test-model', 'who', True)
        ex = provider.LiveLLMExtractor('anthropic', 'test-model', 'sk-test-SECRET',
                                       transport=provider.MockTransport('{"provisions": []}'))
        with self.assertRaises(provider.ExtractionError):
            ex.extract(d2, auth)
        self.assertEqual(ex._transport.calls, [])                  # nothing was sent
        auth_other_model = provider.authorization_for(TEXT_A.encode(), 'anthropic', 'm2', 'w', True)
        with self.assertRaises(provider.ExtractionError):
            ex.extract(d1, auth_other_model)
        self.assertEqual(ex._transport.calls, [])


if __name__ == '__main__':
    unittest.main()
