"""PR #22 independent review, AASC-II-R04 / R05 at workspace and page level.

R04  invalid on-screen drafts are never shown as an approved calibration; sensitivity rows say
     when a stale specification is re-applied to current values (a counterfactual); tail-shape
     alternatives keep the reference's support or are unavailable; every material difference is
     disclosed and several changed assumptions are flagged; adverse-tail columns use the driver's
     economic direction.
R05  the page shows approval and eligibility for future joint simulation separately.
"""
import unittest
from pathlib import Path

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from credit_engine.aasc import methods as M
from workspace.aasc_state import AascWorkspace

ROOT = Path(__file__).resolve().parent.parent
P = dict(bear=0.1, base=0.5, bull=0.9)
BOUNDED = dict(kind='lower', lower=-1.0, upper=None, basis='theoretical')


def loaded():
    w = AascWorkspace()
    w.load_example('Ana')
    return w


class TestR04Comparisons(unittest.TestCase):
    def test_stale_reference_is_labelled_a_counterfactual(self):
        w = loaded()
        w.anchors.set('revenue_growth', 1, P, 'Ana', 'one in ten', 'approved')
        w.ledger.edit([dict(scenario_id='bull', driver_id='revenue_growth', period_index=1,
                            value=0.2)], 'Ana', 'n')
        ref = w.comparison('revenue_growth', 1, P, M.default_spec())['rows'][0]
        self.assertIn('stale', ref['role'])
        self.assertIn('counterfactual', ref['role'])
        self.assertIn('not the approved', ref['role'])

    def test_tail_alternatives_keep_the_support_or_are_unavailable(self):
        alts, why = M.tail_shape_alternatives(M.default_spec())
        self.assertEqual(len(alts), 4)
        self.assertTrue(all(a['support'] == M.default_spec()['support'] for a in alts))
        bounded = M.default_spec('bounded_piecewise_normal_quantile', support=BOUNDED)
        alts, why = M.tail_shape_alternatives(bounded)
        self.assertEqual(alts, [])
        self.assertIn('same support', why)
        self.assertEqual(M.tail_shape_alternatives(M.default_spec('deterministic'))[0], [])

    def test_every_material_difference_is_disclosed(self):
        ref = dict(percentiles=P, spec=M.default_spec())
        alt = dict(percentiles=dict(P, bear=0.2), spec=M.default_spec(
            'piecewise_student_t_quantile', nu=4.0, sources=dict(nu='x'),
            stress=[dict(label='s', value=-0.4)]))
        ch = M.changed_fields(ref, alt)
        for f in ('percentile assignment', 'distribution family', 'tail shape (nu)',
                  'kernel', 'parameter sources', 'stress scenarios'):
            self.assertIn(f, ch)
        w = loaded()
        w.anchors.set('revenue_growth', 1, P, 'Ana', 'one in ten', 'approved')
        w.add_sensitivity('revenue_growth', 1, 'two changes', dict(P, bear=0.2),
                          M.default_spec('piecewise_student_t_quantile', nu=4.0,
                                         sources=dict(nu='x')))
        row = w.comparison('revenue_growth', 1)['rows'][1]
        self.assertTrue(row['multiple_changes'])
        self.assertIn('cannot be attributed', row['attribution_note'])

    def test_adverse_columns_follow_the_economic_direction(self):
        w = loaded()
        vals = w.values_for('reference_rate', 1)          # bear is the HIGH rate
        self.assertGreater(vals['bear'], vals['bull'])
        pct = dict(bear=0.9, base=0.5, bull=0.1)
        w.anchors.set('reference_rate', 1, pct, 'Ana', 'rates', 'approved')
        row = w.comparison('reference_rate', 1)['rows'][0]
        self.assertAlmostEqual(row['adverse_beyond_bear'], 0.1, delta=1e-12)     # P(X > bear)
        self.assertAlmostEqual(row['favourable_beyond_bull'], 0.1, delta=1e-12)  # P(X <= bull)
        self.assertIn('higher', row['adverse_definition'])
        w.anchors.set('revenue_growth', 1, P, 'Ana', 'g', 'approved')
        row = w.comparison('revenue_growth', 1)['rows'][0]
        self.assertAlmostEqual(row['adverse_beyond_bear'], 0.1, delta=1e-12)     # P(X <= bear)
        self.assertIn('lower', row['adverse_definition'])


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestR04R05Page(unittest.TestCase):
    def app(self, driver='revenue_growth'):
        at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=300)
        at.run()
        at.button(key='sidebar_aasc').click().run()
        at.text_input(key='analyst').set_value('Ana').run()
        at.button(key='aasc_example_0').click().run()
        at.selectbox(key='aasc_s_c_driver').set_value(driver).run()
        at.selectbox(key='aasc_s_c_period').set_value(1).run()
        self.assertFalse(at.exception)
        return at

    def k(self, at, name, drv='revenue_growth'):
        return f'aasc_{name}_{drv}_1_{at.session_state["aasc_ver"]}'

    def test_invalid_stress_text_with_an_approved_record_is_not_shown_as_approved(self):
        at = self.app()
        at.text_area(key=self.k(at, 'why')).set_value('one in ten').run()
        at.button(key=f'aasc_save_approved_{at.session_state["aasc_ver"]}').click().run()
        self.assertTrue(any('Approved' in s.value for s in at.success))
        at.text_area(key=self.k(at, 'stress')).set_value('not a valid line').run()
        self.assertFalse(at.exception)
        self.assertFalse(any('Approved' in s.value for s in at.success))
        self.assertTrue(any('INVALID DRAFT' in w.value for w in list(at.warning) + list(at.error)))

    def test_tail_button_unavailable_for_a_bounded_reference(self):
        at = self.app()
        at.selectbox(key=self.k(at, 'meth')).set_value('bounded_piecewise_normal_quantile').run()
        self.assertTrue(at.button(key=f'aasc_alt_tails_{at.session_state["aasc_ver"]}').disabled)

    def test_eligibility_is_shown_separately_from_approval(self):
        at = self.app()
        at.text_area(key=self.k(at, 'why')).set_value('one in ten').run()
        at.button(key=f'aasc_save_approved_{at.session_state["aasc_ver"]}').click().run()
        txt = ' '.join(x.value for x in list(at.error) + list(at.warning) + list(at.info) +
                       list(at.caption) + list(at.markdown))
        self.assertIn('NOT ELIGIBLE for future joint or production simulation', txt)
        self.assertIn('outside the hard economic domain', txt)
        self.assertIn('Hard economic domain', txt)


if __name__ == '__main__':
    unittest.main()
