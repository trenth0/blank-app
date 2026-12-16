"""CV11 W5: integrated path audit page (headless Streamlit)."""
import unittest
from pathlib import Path

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from workspace import progress

ROOT = Path(__file__).resolve().parent.parent
P = progress.PAGES
N = 24


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestIntegratedAudit(unittest.TestCase):
    def test_covenant_path_classes_and_context_panels(self):
        at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=300)
        at.run()
        s = at.session_state['ws']
        s.load_covenant_example()
        s.settings.update(path_count=N)
        for side in 'AB':
            s.cov.confirm(side, 'analyst')
        s.execute()
        at.sidebar.radio[0].set_value(P[8]).run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        sel = [x for x in at.selectbox if x.label == 'Path class'][0]
        cov = [o for o in sel.options if o.startswith('Covenant:')]
        self.assertTrue(cov)
        sel.set_value(next(o for o in cov if 'event of default observed' in o)).run()
        at.button(key=[b.key for b in at.button if 'Inspect' in b.label][0]).click().run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        text = ' '.join(m.value for m in at.subheader)
        self.assertIn('Covenant context of path', text)
        self.assertTrue(any('no acceleration' in c.value or 'nothing is enforced' in c.value
                            for c in at.caption))
        self.assertGreaterEqual(len(at.dataframe), 3)
        # a covenant edit makes the covenant results stale: the context panel is withheld
        s.cov.set_notice('A', 'SPR', 'unknown')
        self.assertEqual(s.cov_result_status()[0], 'stale')
        at.run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        self.assertTrue(any('STALE' in m.value for m in at.markdown))
        self.assertFalse(any(sh.value.startswith('Covenant context') and 'path' in sh.value
                             and not any('STALE' in m.value for m in at.markdown)
                             for sh in at.subheader))


if __name__ == '__main__':
    unittest.main()
