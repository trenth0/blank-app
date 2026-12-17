"""AASC Tranche II calibration workspace (headless Streamlit page tests; not a browser)."""
import unittest
from pathlib import Path

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestCalibrationPage(unittest.TestCase):
    def app(self, driver='revenue_growth', period=1):
        at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=300)
        at.run()
        at.button(key='sidebar_aasc').click().run()
        at.text_input(key='analyst').set_value('Ana').run()
        at.button(key='aasc_example_0').click().run()
        at.selectbox(key='aasc_s_c_driver').set_value(driver).run()
        at.selectbox(key='aasc_s_c_period').set_value(period).run()
        self.assertFalse(at.exception)
        return at

    def key(self, at, name, drv='revenue_growth', per=1):
        return f'aasc_{name}_{drv}_{per}_{at.session_state["aasc_ver"]}'

    def v(self, at):
        return at.session_state['aasc_ver']

    def texts(self, at):
        return ' '.join([x.value for x in at.warning] + [x.value for x in at.error] +
                        [x.value for x in at.success] + [x.value for x in at.info] +
                        [x.value for x in at.caption] + [x.value for x in at.markdown])

    def test_student_t_needs_an_explicit_nu_and_source_then_can_be_approved(self):
        at = self.app()
        at.selectbox(key=self.key(at, 'meth')).set_value('piecewise_student_t_quantile').run()
        self.assertFalse(at.exception)
        self.assertIn('nu', ' '.join(x.value for x in at.error))          # no default nu
        at.number_input(key=self.key(at, 'nu')).set_value(5.0).run()
        at.text_input(key=self.key(at, 'nusrc')).set_value('synthetic downturn study').run()
        at.text_area(key=self.key(at, 'why')).set_value('heavier tails than normal').run()
        at.button(key=f'aasc_save_approved_{self.v(at)}').click().run()
        self.assertFalse(at.exception)
        a = at.session_state['ws'].aasc
        self.assertIn('Quantiles: P0.1', self.texts(at))
        rec = a.anchors.get('revenue_growth', 1)
        self.assertEqual((rec['status'], rec['spec']['method'], rec['spec']['nu']),
                         ('approved', 'piecewise_student_t_quantile', 5.0))
        self.assertTrue(any('Approved calibration' in x.value for x in at.success))
        at.number_input(key=self.key(at, 'nu')).set_value(3.0).run()     # not saved
        self.assertTrue(any('UNSAVED DRAFT' in x.value for x in at.warning))
        self.assertFalse(any('Approved calibration' in x.value for x in at.success))
        self.assertEqual(a.anchors.get('revenue_growth', 1)['spec']['nu'], 5.0)

    def test_undefined_moments_are_displayed_as_undefined(self):
        at = self.app()
        at.selectbox(key=self.key(at, 'meth')).set_value('piecewise_student_t_quantile').run()
        at.number_input(key=self.key(at, 'nu')).set_value(1.0).run()
        at.text_input(key=self.key(at, 'nusrc')).set_value('extreme sensitivity').run()
        self.assertFalse(at.exception)
        vals = {m.label: m.value for m in at.metric}
        self.assertEqual(vals['Implied mean'], 'undefined')
        self.assertIn('UNDEFINED', self.texts(at))

    def test_bounded_driver_is_refused_until_the_bounded_method_is_chosen(self):
        at = self.app('customer_retention', 1)
        self.assertIn('bounded method', ' '.join(x.value for x in at.error))
        drv = 'customer_retention'
        at.selectbox(key=self.key(at, 'meth', drv)).set_value(
            'bounded_piecewise_normal_quantile').run()
        self.assertFalse(at.exception)
        self.assertFalse(any('REFUSED' in x.value for x in at.error))
        at.text_area(key=self.key(at, 'why', drv)).set_value('retention is a fraction').run()
        at.button(key=f'aasc_save_approved_{self.v(at)}').click().run()
        a = at.session_state['ws'].aasc
        rec = a.anchors.get(drv, 1)
        self.assertEqual((rec['status'], rec['spec']['support']['basis']),
                         ('approved', 'theoretical'))
        self.assertIn('Quadrature error ESTIMATE (Richardson, not a rigorous bound)',
                      self.texts(at))
        self.assertIn('Rigorous omitted-tail bound', self.texts(at))

    def test_deterministic_treatment_shows_a_point_mass(self):
        at = self.app('cash_tax_rate', 1)
        drv = 'cash_tax_rate'
        at.selectbox(key=self.key(at, 'meth', drv)).set_value('deterministic').run()
        self.assertFalse(at.exception)
        self.assertTrue(any('Point mass' in x.value for x in at.info))
        at.text_area(key=self.key(at, 'why', drv)).set_value('statutory rate').run()
        at.button(key=f'aasc_save_approved_{self.v(at)}').click().run()
        self.assertFalse(at.exception)        # the provenance history renders a record without
        rec = at.session_state['ws'].aasc.anchors.get(drv, 1)          # percentiles
        self.assertEqual((rec['status'], rec['percentiles']), ('approved', None))

    def test_tail_comparison_never_changes_the_saved_calibration(self):
        at = self.app()
        at.text_area(key=self.key(at, 'why')).set_value('one in ten').run()
        at.button(key=f'aasc_save_approved_{self.v(at)}').click().run()
        a = at.session_state['ws'].aasc
        hist = a.anchors.history()
        at.button(key=f'aasc_alt_tails_{self.v(at)}').click().run()
        self.assertFalse(at.exception)
        self.assertEqual(a.anchors.history(), hist)
        self.assertEqual(len(a.sensitivities[('revenue_growth', 1)]), 4)
        df = [d.value for d in at.dataframe if 'Changed vs reference' in d.value.columns][0]
        self.assertEqual(len(df), 5)
        self.assertEqual(df.iloc[0]['Role'], 'saved, approved')
        self.assertTrue(all('tail shape (nu)' in c for c in df['Changed vs reference'][1:]))
        self.assertTrue((abs(df['P50'] - 0.10) < 1e-12).all())

    def test_stress_scenarios_and_severe_threshold(self):
        at = self.app()
        at.text_area(key=self.key(at, 'stress')).set_value('pandemic shock: -0.35\nbad line').run()
        self.assertIn('stress line 2', ' '.join(x.value for x in at.error))
        self.assertTrue(at.button(key=f'aasc_save_approved_{self.v(at)}').disabled)
        at.text_area(key=self.key(at, 'stress')).set_value('pandemic shock: -0.35').run()
        at.number_input(key='aasc_s_thr_revenue_growth_1').set_value(-0.2).run()
        self.assertFalse(at.exception)
        frames = [d.value for d in at.dataframe]
        self.assertTrue(any('Stress scenario' in f.columns for f in frames))
        thr = [f for f in frames if 'Average beyond (conditional)' in f.columns][0]
        below = thr[thr['Side'] == 'below'].iloc[0]
        self.assertEqual(below['Adverse side'], 'yes')
        self.assertLess(below['Average beyond (conditional)'], -0.2)


if __name__ == '__main__':
    unittest.main()
