"""AASC-IV-R05 dashboard reproduction tests (AppTest): unavailable NPV / hurdle statistics when
no path is resolved, conditional labelling, settings-bound current / historical status of the
displayed evaluation, the comparison's own status after a structure switch, and a previous
result kept visible as HISTORICAL after the run stops being current."""
import unittest

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from tests import test_workspace_aasc_t4 as W


@unittest.skipIf(AppTest is None, 'streamlit testing unavailable')
class TestR05Dashboard(unittest.TestCase):
    app = W.TestCreditTab.app
    text = staticmethod(W.TestCreditTab.text)

    def run_eval(self, at, terminal, rates=True, button='aasc_t4_go'):
        at.radio(key='aasc_t4_terminal').set_value(terminal)
        if rates:
            at.checkbox(key='aasc_t4_use_d').check()
            at.checkbox(key='aasc_t4_use_h').check()
        at.run()
        at.button(key=button).click().run()
        self.assertFalse(at.exception, [e.value for e in at.exception])

    def test_mixed_resolution_with_rates_is_labelled_conditional(self):
        at, w, run = self.app()
        self.run_eval(at, 'unresolved')
        txt = self.text(at)
        self.assertIn('CURRENT evaluation', txt)
        self.assertIn('CONDITIONAL return statistics', txt)
        self.assertIn('not an unconditional expected outcome', txt)

    def test_all_unresolved_with_rates_renders_unavailable(self):
        import json
        from pathlib import Path
        from credit_engine.aasc.contractual import baseline_from_assumptions, evaluate
        from tests.test_aasc_t4_credit import financing_to_contract, tl
        at, w, run = self.app()
        root = Path(__file__).resolve().parent.parent
        asm = json.loads((root / 'assumptions.json').read_text())
        b = baseline_from_assumptions(asm, 'base', w.anchors.forecast.snapshot(), horizon=2)
        fin = dict(cash_sweep=dict(method='none', pct=0.0), repay_revolver_from_excess_cash=True,
                   maturity_funding=dict(method='refinancing_first'),
                   maturity_shortfall_treatment='all_or_nothing', facilities=[tl(P=20.0)])
        rec = evaluate(run, w.dependence, b, financing_to_contract(fin, 'SMALL', 2),
                       dict(terminal_claims='unresolved', discount_rate=0.08, hurdle_rate=0.09))
        self.assertEqual(rec.results['returns']['resolved_path_count'], 0)
        at.session_state['aasc_t4_rec'] = rec
        at.run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        txt = self.text(at)
        self.assertIn('NPV unavailable: unavailable: no resolved path (0 of', txt)
        self.assertIn('P(NPV at hurdle < 0): unavailable', txt)
        self.assertIn('IRR statistics unavailable', txt)
        self.assertIn('HISTORICAL evaluation', txt)        # not the displayed contract / settings

    def test_settings_change_makes_the_displayed_result_historical(self):
        at, w, run = self.app()
        self.run_eval(at, 'book_value_at_horizon')
        self.assertIn('CURRENT evaluation', self.text(at))
        at.number_input(key='aasc_t4_d').set_value(0.05).run()
        txt = self.text(at)
        self.assertIn('HISTORICAL evaluation', txt)
        self.assertIn('settings', txt)

    def test_comparison_has_its_own_status(self):
        at, w, run = self.app()
        self.run_eval(at, 'book_value_at_horizon', button='aasc_t4_go2')
        self.assertIn('CURRENT comparison', self.text(at))
        opts = at.selectbox(key='aasc_t4_contract').options
        at.selectbox(key='aasc_t4_contract').set_value(opts[1]).run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        txt = self.text(at)
        self.assertIn('HISTORICAL comparison', txt)
        self.assertIn('HISTORICAL evaluation', txt)

    def test_previous_result_stays_visible_as_historical_after_withdrawal(self):
        at, w, run = self.app()
        self.run_eval(at, 'book_value_at_horizon')
        w.dependence.withdraw('Ana')
        at.run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        txt = self.text(at)
        self.assertIn('No CURRENT approved run', txt)
        self.assertIn('HISTORICAL evaluation', txt)
        self.assertIn('7. Credit outputs', txt)


if __name__ == '__main__':
    unittest.main()
