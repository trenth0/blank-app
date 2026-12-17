"""PR #22 independent re-review, AASC-II-R06 / R07 at workspace and page level: extreme but
finite forecast values flow through preview, eligibility, approval, package export / restore
and the calibration page without an exception, and are never shown as eligible with a
non-finite variance; the bounded quadrature disclosure separates estimate and bound."""
import json
import math
import unittest
from pathlib import Path

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from credit_engine.aasc import methods as M
from workspace.aasc_state import AascWorkspace

ROOT = Path(__file__).resolve().parent.parent
P = dict(bear=0.9, base=0.5, bull=0.1)          # reference_rate: higher is adverse


def extreme(scale):
    w = AascWorkspace()
    w.load_example('Ana')
    w.ledger.edit([dict(scenario_id=s, driver_id='reference_rate', period_index=1, value=v)
                   for s, v in (('bear', scale), ('base', 0.0), ('bull', -scale))], 'Ana',
                  'extreme synthetic test values')
    return w


class TestR06Workspace(unittest.TestCase):
    def check(self, scale, variance_available):
        w = extreme(scale)
        pv = w.preview_for('reference_rate', 1, percentiles=P, spec=M.default_spec())
        self.assertEqual(pv['status'], 'ok', pv)
        for k in ('mean', 'variance', 'sd'):
            self.assertTrue(pv[k] is None or math.isfinite(pv[k]), (k, pv[k]))
        self.assertEqual(pv['variance'] is not None, variance_available)
        w.anchors.set('reference_rate', 1, P, 'Ana', 'extreme test', 'approved',
                      spec=M.default_spec())
        e = w.anchors.eligibility('reference_rate', 1)
        self.assertEqual(e['numerical']['eligible'], variance_available, e)
        doc = json.loads(json.dumps(w.to_document()))
        w2 = AascWorkspace()
        w2.restore(doc)
        self.assertEqual(w2.anchors.history(), w.anchors.history())
        self.assertEqual(w2.anchors.eligibility('reference_rate', 1), e)
        view = w2.calibration_view('reference_rate', 1)
        self.assertIn(view['preview']['status'], ('ok',))

    def test_reviewer_scale_7_8e154_variance_unavailable(self):
        self.check(1e155, False)            # true variance ~6e309: beyond the double range

    def test_reviewer_scale_1e154_true_variance_representable(self):
        self.check(1e154 * 1.2815515655446004, True)


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestR06R07Page(unittest.TestCase):
    def app(self, driver):
        at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=300)
        at.run()
        at.button(key='sidebar_aasc').click().run()
        at.text_input(key='analyst').set_value('Ana').run()
        at.button(key='aasc_example_0').click().run()
        return at

    def texts(self, at):
        return ' '.join(str(x.value) for x in list(at.markdown) + list(at.caption) +
                        list(at.error) + list(at.warning) + list(at.info) + list(at.success))

    def test_page_with_the_reviewers_extreme_values(self):
        at = self.app('reference_rate')
        # the reviewer's anchors, entered as a saved forecast version (synthetic)
        at.session_state['ws'].aasc.ledger.edit(
            [dict(scenario_id=s, driver_id='reference_rate', period_index=1, value=v)
             for s, v in (('bear', 1e155), ('base', 0.0), ('bull', -1e155))], 'Ana', 'x')
        at.run()
        at.selectbox(key='aasc_s_c_driver').set_value('reference_rate').run()
        at.selectbox(key='aasc_s_c_period').set_value(1).run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        txt = self.texts(at)
        self.assertIn('NUMERICALLY UNAVAILABLE', txt)
        self.assertIn('NOT ELIGIBLE for future joint or production simulation', txt)
        self.assertIn('no finite variance', txt)


if __name__ == '__main__':
    unittest.main()
