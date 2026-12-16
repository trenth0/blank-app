"""CV11 W6: covenant downloads, verification and document clauses (headless Streamlit)."""
import unittest
from pathlib import Path

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from workspace import cov_export, progress
from workspace.extraction import provider

ROOT = Path(__file__).resolve().parent.parent
P = progress.PAGES
N = 24


def app():
    at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=300)
    at.run()
    return at


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestCovenantExportPage(unittest.TestCase):
    def test_downloads_are_offered_only_after_verification_and_hidden_when_stale(self):
        at = app()
        s = at.session_state['ws']
        s.load_covenant_example()
        s.settings.update(path_count=N)
        for side in 'AB':
            s.cov.confirm(side, 'analyst')
        s.execute()
        at.sidebar.radio[0].set_value(P[9]).run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        self.assertTrue(any('Verify the covenant results' in i.value for i in at.info))
        at.button(key='cov_verify').click().run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        self.assertIsNotNone(cov_export.verification(s))
        self.assertEqual(s.engine.calls['export_verification'], 1)
        self.assertFalse(any('Verify the covenant results' in i.value for i in at.info))
        s.cov.set_notice('A', 'SPR', 'unknown')               # stale: nothing offered as current
        at.run()
        self.assertTrue(any('STALE' in w.value and 'covenant' in w.value.lower()
                            for w in at.warning))


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestDocumentClausesPanel(unittest.TestCase):
    def test_clauses_are_listed_with_source_and_not_executed(self):
        at = app()
        s = at.session_state['ws']
        text = (ROOT / 'examples' / 'deal_sheets' / 'deal_sheet_A.txt').read_bytes()
        s.ingest('A', 'sheet_A.txt', text, provider.OfflineDeterministicExtractor())
        at.sidebar.radio[0].set_value(P[4]).run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        labels = [e.label for e in at.expander]
        self.assertTrue(any(l.startswith('Covenant clauses in the Deal A document')
                            for l in labels))
        self.assertTrue(any('Maximum Total Net Leverage Ratio of 5.50x' in c.value
                            for c in at.code))
        self.assertFalse(s.cov.has_covenants('A'))             # nothing adopted automatically


if __name__ == '__main__':
    unittest.main()
