"""Workspace UI refinement (owner request 2026-12-14): dark theme, step navigation, post-run
summary and results navigation. Headless (streamlit.testing); not a visual/browser test."""
import re
import unittest
from pathlib import Path

try:
    from streamlit.testing.v1 import AppTest

    from workspace.ui import kit
except ImportError:
    AppTest = kit = None

from workspace import fmt, progress, report
from workspace.ui import palette as theme

ROOT = Path(__file__).resolve().parent.parent
P = progress.PAGES


def lum(hexcol):
    c = [int(hexcol[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def contrast(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def app():
    at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=180)
    at.run()
    assert not at.exception
    return at


def go(at, page):
    at.sidebar.radio[0].set_value(page).run()
    assert not at.exception


def md(at):
    return '\n'.join(m.value for m in at.markdown)


def ran(at):
    at.session_state['ws'].settings.update(path_count=20, bootstrap_resamples=200)
    go(at, P[5])
    at.button(key='run').click().run()
    assert not at.exception
    return at


class TestTheme(unittest.TestCase):
    cfg = dict(re.findall(r'^(\w+) = "([^"]*)"', (ROOT / '.streamlit' / 'config.toml').read_text().split('[server]')[0], re.M))

    def test_dark_base_with_purple_and_blue_accents(self):
        self.assertEqual(self.cfg['base'], 'dark')
        self.assertLess(lum(self.cfg['backgroundColor']), 0.02)          # near-black
        self.assertLess(lum(self.cfg['secondaryBackgroundColor']), 0.03)
        r, g, b = (int(self.cfg['primaryColor'][i:i + 2], 16) for i in (1, 3, 5))
        self.assertTrue(b > g and r > g)                                   # purple
        self.assertTrue(theme.PALETTE['blue'][5:] > theme.PALETTE['blue'][1:3])  # blue-dominant

    def test_text_is_high_contrast_on_every_surface(self):
        for surface in (self.cfg['backgroundColor'], self.cfg['secondaryBackgroundColor'],
                        theme.PALETTE['panel2']):
            self.assertGreaterEqual(contrast(self.cfg['textColor'], surface), 12)
            self.assertGreaterEqual(contrast(theme.PALETTE['muted'], surface), 7)
        self.assertGreaterEqual(contrast(self.cfg['primaryColor'], self.cfg['backgroundColor']), 5)

    @unittest.skipIf(AppTest is None, 'streamlit not installed')
    def test_stylesheet_is_applied_and_has_no_light_surfaces(self):
        at = app()
        css = next(m.value for m in at.markdown if '.ws-hero' in m.value or '.ws-step' in m.value)
        self.assertIn('#8b7cf6', css)
        self.assertIn('#4f9dff', css)
        for light in ('#ffffff;\n', 'background: #fff;', '#f7f8fa', '#fff7e8'):
            self.assertNotIn(f'background: {light}', css)
        self.assertNotIn('#f7f8fa', css)


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestStepNavigation(unittest.TestCase):
    def test_home_is_a_clean_launcher_without_duplicate_progress_list(self):
        at = app()
        self.assertIn('ws-hero', md(at))
        keys = {b.key for b in at.button}
        self.assertTrue({'home_new', 'home_example', 'home_upload', 'home_open_saved'} <= keys)
        self.assertFalse(any(k.startswith('home_go_') for k in keys))
        self.assertNotIn('class="ws-steps"', md(at))                  # stepper is for the sections
        self.assertTrue({'nav_back', 'nav_next'}.isdisjoint(keys))     # Home has Continue
        self.assertIn('home_continue', keys)

    def test_step_indicator_marks_exactly_the_active_section(self):
        at = app()
        for i in (1, 4, 9):
            go(at, P[i])
            html = md(at)
            self.assertEqual(html.count('class="ws-step '), 9)
            self.assertEqual(html.count('ws-step done active') + html.count('ws-step todo active')
                             + html.count('ws-step attention active')
                             + html.count('ws-step optional active'), 1)
            chip = html[html.index(' active"'):][:260]
            self.assertIn(kit.title_case(P[i].split('. ', 1)[1]), chip)
        for phase in ('Inputs', 'Run', 'Outputs'):
            self.assertIn(f'title="{phase}"', md(at))

    def test_next_and_back_walk_the_whole_workflow_in_order(self):
        at = app()
        at.session_state['ws'].settings.update(path_count=20, bootstrap_resamples=200)
        go(at, P[1])
        seen = [P[0], at.sidebar.radio[0].value]
        for _ in range(len(P) - 2):
            at.button(key='nav_next').click().run()
            self.assertFalse(at.exception)
            seen.append(at.sidebar.radio[0].value)
            if seen[-1] == P[1]:
                self.assertIn(kit.title_case(P[2]), at.button(key='nav_next').label)
        self.assertEqual(seen, list(P))
        self.assertNotIn('nav_next', {b.key for b in at.button})          # last page
        at.button(key='nav_back').click().run()
        self.assertEqual(at.sidebar.radio[0].value, P[8])

    def test_next_button_names_its_destination(self):
        at = app()
        go(at, P[3])
        self.assertEqual(at.button(key='nav_next').label, f'{kit.title_case(P[4])} →')
        self.assertEqual(at.button(key='nav_back').label, f'← {kit.title_case(P[2])}')


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestPostRunSummary(unittest.TestCase):
    def test_before_a_run_the_page_says_where_results_will_appear(self):
        at = app()
        go(at, P[5])
        self.assertNotIn('Analysis complete', md(at))
        self.assertTrue(any('No results yet' in i.value for i in at.info))
        self.assertIn('Ready to run', md(at))
        self.assertFalse(at.button(key='run').disabled)
        self.assertNotIn('goto_results', {b.key for b in at.button})

    def test_not_ready_state_is_explained_and_run_is_disabled(self):
        at = app()
        at.session_state['ws'].deal_b['facilities'][0]['commitment'] = None
        go(at, P[5])
        self.assertIn('Not ready', md(at))
        self.assertTrue(at.button(key='run').disabled)

    def test_success_banner_and_compact_summary_use_the_real_numbers(self):
        at = ran(app())
        text = md(at)
        self.assertIn('Analysis complete', text)
        self.assertIn('6 Risk comparison', text)
        labels = {m.label: m.value for m in at.metric}
        for lab in ('Deal A Default Frequency', 'Deal B Default Frequency',
                    'Deal A Borrower-Claim Expected Loss (USD m)',
                    'Deal B Borrower-Claim Expected Loss (USD m)', 'Paths per Structure'):
            self.assertIn(lab, labels)
        r = at.session_state['ws'].run
        rows = {x['metric']: x for x in report.summary_rows(r)}
        pdr = rows['Model-implied borrower default frequency']
        elr = rows['Borrower claim expected loss']
        self.assertEqual(labels['Deal A Default Frequency'], fmt.by_unit(pdr['deal_a'], pdr['unit']))
        self.assertEqual(labels['Deal B Borrower-Claim Expected Loss (USD m)'], fmt.by_unit(elr['deal_b'], elr['unit']))
        self.assertEqual(labels['Paths per Structure'], '20')
        self.assertIn('Key difference', text)
        self.assertIn(fmt.by_unit(elr['difference'], elr['difference_unit'], True), text)

    def test_summary_keeps_the_partial_coverage_disclosure(self):
        at = ran(app())
        stmt = at.session_state['ws'].run.coverage['statement']
        self.assertIn(stmt, ' '.join(c.value for c in at.caption))

    def test_results_buttons_go_to_the_right_outputs(self):
        for key, page in (('goto_results', P[6]), ('goto_attr', P[7]), ('goto_audit', P[8])):
            at = ran(app())
            self.assertIn(key, {b.key for b in at.button})
            at.button(key=key).click().run()
            self.assertFalse(at.exception)
            self.assertEqual(at.sidebar.radio[0].value, page, key)
        at = ran(app())
        labels = {b.label for b in at.button}
        self.assertTrue({'View Risk Comparison', 'View Attribution', 'View Path Audit'} <= labels)
        self.assertIn('download_report_run', {d.key for d in at.get('download_button')})

    def test_stale_results_hide_the_summary_and_the_download(self):
        at = ran(app())
        at.session_state['ws'].deal_b['facilities'][0]['commitment'] = 31.0
        go(at, P[5])
        self.assertNotIn('Analysis complete', md(at))
        self.assertIn('STALE', md(at))
        self.assertNotIn('download_report_run', {d.key for d in at.get('download_button')})
        self.assertNotIn('goto_results', {b.key for b in at.button})

    def test_a_refused_run_is_reported_as_failed_with_no_results(self):
        at = app()
        ws = at.session_state['ws']
        ws.settings.update(path_count=20, bootstrap_resamples=200)
        go(at, P[5])
        orig = ws.execute

        def boom(*a, **k):
            raise RuntimeError('synthetic backend refusal')
        ws.execute = boom
        at.button(key='run').click().run()
        ws.execute = orig
        text = md(at)
        self.assertIn('The latest run attempt failed', text)
        self.assertIn('synthetic backend refusal', text)
        self.assertNotIn('Analysis complete', text)
        self.assertIsNone(ws.run)

    def test_home_shows_the_latest_results_after_a_run(self):
        at = ran(app())
        go(at, P[0])
        self.assertIn('Your Latest Results', {s.value for s in at.subheader})
        self.assertIn('goto_results', {b.key for b in at.button})

    def test_output_pages_keep_their_disclosures(self):
        at = ran(app())
        at.button(key='goto_results').click().run()
        self.assertTrue(any('EXECUTED FINANCING PROVISIONS ONLY' in w.value for w in at.warning))


def refused_session(at):
    from workspace import forecast as fc
    ws = at.session_state['ws']
    ws.settings.update(path_count=20, bootstrap_resamples=200)
    ws.forecast = fc.synthetic_example(7)             # shipped structure, 7 years: refusals
    ws.execute()
    return ws


def undetermined_session(at):
    ws = at.session_state['ws']
    ws.settings.update(path_count=20, bootstrap_resamples=200)
    ws.forecast['history'] = []
    ws.forecast['company']['opening_cash'] = 10.0
    for y in ws.forecast['years']:
        y['ebitda_margin'] = 0.05
    ws.execute()
    return ws


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestIncompleteAndFailedStates(unittest.TestCase):
    """UI-R01: execution failure, completed evaluation with incomplete risk results, and a
    complete result are three different states."""

    def test_refused_paths_are_not_reported_as_a_complete_analysis(self):
        at = app()
        ws = refused_session(at)
        go(at, P[5])
        text = md(at)
        self.assertNotIn('Analysis complete', text)
        self.assertIn('risk results are INCOMPLETE', text)
        n = ws.run.risk_a['status_counts']['refused']
        self.assertGreater(n, 0)
        errs = ' '.join(e.value for e in at.error)
        self.assertIn(f'Deal A: {n} of 20 paths REFUSED', errs)
        self.assertIn('neither excluded nor counted as zero', errs)
        self.assertIn('Paired comparison refused', errs)
        labels = {m.label: m.value for m in at.metric}
        self.assertEqual(labels['Deal A Default Frequency'], 'Not available')
        self.assertEqual(labels['Deal B Borrower-Claim Expected Loss (USD m)'], 'Not available')
        self.assertTrue(any('Not available: refused paths present' in c.value for c in at.caption))
        self.assertIn('Key difference:** not available', text)

    def test_incomplete_results_keep_diagnostic_navigation_and_a_labelled_export(self):
        at = app()
        ws = refused_session(at)
        go(at, P[5])
        self.assertTrue({'goto_results', 'goto_attr', 'goto_audit'} <= {b.key for b in at.button})
        dl = {d.key: d for d in at.get('download_button')}
        self.assertIn('download_report_run', dl)
        self.assertIn('incomplete results', dl['download_report_run'].proto.label)
        from workspace import export
        env = export.run_bundle(ws)['envelope']['result_completeness']
        self.assertEqual(env['status'], 'incomplete')
        self.assertEqual({i['kind'] for i in env['issues']}, {'refused_paths', 'comparison_refused'})
        self.assertEqual([i['count'] for i in env['issues'] if i['kind'] == 'refused_paths'][0],
                         ws.run.risk_a['status_counts']['refused'])
        at.button(key='goto_results').click().run()
        self.assertEqual(at.sidebar.radio[0].value, P[6])

    def test_refused_comparison_with_complete_standalone_values_shows_no_key_difference(self):
        # Presentation fixture: complete standalone estimates, paired comparison refused.
        at = ran(app())
        ws = at.session_state['ws']
        ws.run.comparison_refusal = ['fixture: paired comparison refused']
        go(at, P[5])
        text = md(at)
        self.assertNotIn('Key difference (Deal B', text)
        self.assertIn('Key difference:** not available', text)
        self.assertIn('refused the paired comparison', text)
        labels = {m.label: m.value for m in at.metric}
        self.assertNotEqual(labels['Deal A Default Frequency'], 'Not available')
        self.assertNotEqual(labels['Deal B Borrower-Claim Expected Loss (USD m)'],
                            'Not available')                       # standalone kept
        self.assertTrue(any('fixture: paired comparison refused' in e.value for e in at.error))
        self.assertTrue({'goto_results', 'goto_attr', 'goto_audit'} <= {b.key for b in at.button})
        self.assertIn('download_report_run', {d.key for d in at.get('download_button')})

    def test_undetermined_recovery_keeps_pd_but_not_the_loss(self):
        at = app()
        ws = undetermined_session(at)
        go(at, P[5])
        text = md(at)
        self.assertNotIn('Analysis complete', text)
        self.assertIn('INCOMPLETE', text)
        self.assertTrue(any('recoveries are undetermined' in w.value for w in at.warning))
        labels = {m.label: m.value for m in at.metric}
        self.assertNotEqual(labels['Deal A Default Frequency'], 'Not available')
        self.assertEqual(labels['Deal A Borrower-Claim Expected Loss (USD m)'], 'Not available')
        self.assertEqual(ws.run.risk_a['recovery_complete'], False)

    def test_complete_result_is_labelled_complete_in_the_export(self):
        at = ran(app())
        from workspace import export
        self.assertEqual(export.run_bundle(at.session_state['ws'])['envelope']
                         ['result_completeness'], dict(status='complete', issues=[]))

    def fail_next_run(self, at, message):
        ws = at.session_state['ws']
        orig = ws.execute

        def boom(*a, **k):
            raise RuntimeError(message)
        ws.execute = boom
        at.button(key='run').click().run()
        ws.execute = orig
        return ws

    def test_failed_rerun_is_distinguished_from_the_retained_earlier_run(self):
        at = ran(app())
        ws = self.fail_next_run(at, 'transient backend refusal')
        text = md(at)
        self.assertIn('The latest run attempt failed', text)
        self.assertIn('transient backend refusal', text)
        self.assertIn('Earlier run retained', text)
        self.assertNotIn('Analysis complete', text)
        self.assertNotIn('Key difference (Deal B', text)
        self.assertIsNotNone(ws.run)                       # kept, but not presented as new
        at.button(key='run').click().run()                 # a successful rerun clears it
        self.assertNotIn('latest run attempt failed', md(at))
        self.assertIn('Analysis complete', md(at))
        self.assertIsNone(ws.run_error)

    def test_error_text_is_html_escaped(self):
        at = app()
        at.session_state['ws'].settings.update(path_count=20, bootstrap_resamples=200)
        go(at, P[5])
        self.fail_next_run(at, '<script>alert(1)</script> & <b>x</b>')
        text = md(at)
        self.assertNotIn('<script>', text)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt; &amp; &lt;b&gt;x&lt;/b&gt;', text)

    def test_error_is_bound_to_the_inputs_and_cleared_by_reset_and_restore(self):
        at = app()
        ws = at.session_state['ws']
        ws.settings.update(path_count=20, bootstrap_resamples=200)
        go(at, P[5])
        self.fail_next_run(at, 'boom')
        self.assertIn('latest run attempt failed', md(at))
        ws.deal_b['facilities'][0]['commitment'] = 31.0          # inputs changed: obsolete
        go(at, P[0])
        at.button(key='home_new').click().run()
        go(at, P[5])
        self.assertNotIn('latest run attempt failed', md(at))
        # reset: a new example session carries no error, also on Home
        go(at, P[0])
        at.button(key='home_example').click().run()
        go(at, P[0])
        self.assertNotIn('latest run attempt failed', md(at))
        self.assertIsNone(at.session_state['ws'].run_error)

    def test_restore_does_not_carry_a_failure_over(self):
        from workspace import export
        from workspace.state import WorkspaceSession
        src = WorkspaceSession()
        src.run_error = dict(message='old', key=src.current_key())
        r = WorkspaceSession()
        export.restore_inputs(r, __import__('json').loads(
            __import__('json').dumps(export.analysis_bundle(src))))
        self.assertIsNone(r.run_error)


if __name__ == '__main__':
    unittest.main()
