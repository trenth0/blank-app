"""AASC-IV-R09 dashboard reproduction (AppTest): a paired comparison whose return deltas are
unavailable shows the actual nested reason, while the credit comparison stays visible."""
import copy
import unittest

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from tests import test_workspace_aasc_t4 as W


@unittest.skipIf(AppTest is None, 'streamlit testing unavailable')
class TestR09DashboardReasons(unittest.TestCase):
    app = W.TestCreditTab.app
    text = staticmethod(W.TestCreditTab.text)

    def test_unavailable_paired_return_deltas_show_their_reason(self):
        at, w, run = self.app()
        at.radio(key='aasc_t4_terminal').set_value('book_value_at_horizon')
        at.checkbox(key='aasc_t4_use_d').check().run()
        at.button(key='aasc_t4_go2').click().run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        cm = dict(at.session_state['aasc_t4_cmp'])
        c = copy.deepcopy(cm['cmp'])
        c['returns']['delta_npv'] = dict(value=None, reason='numerical_failure: synthetic reason')
        c['returns']['delta_irr'] = dict(value=None, reason='no path with a defined IRR on both')
        cm['cmp'] = c
        at.session_state['aasc_t4_cmp'] = cm
        at.run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        txt = self.text(at)
        self.assertIn('numerical_failure: synthetic reason', txt)
        self.assertIn('no path with a defined IRR on both', txt)
        self.assertIn('9. Structure Comparison', txt)


if __name__ == '__main__':
    unittest.main()
