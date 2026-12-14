"""Workspace UI refinement (owner request 2026-12-14): dark theme, step navigation, post-run
summary and results navigation. Headless (streamlit.testing); not a visual/browser test."""
import re
import unittest
from pathlib import Path

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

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
    go(at, P[4])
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
        for i in (1, 4, 8):
            go(at, P[i])
            html = md(at)
            self.assertEqual(html.count('class="ws-step '), 8)
            self.assertEqual(html.count('ws-step done active') + html.count('ws-step todo active')
                             + html.count('ws-step attention active')
                             + html.count('ws-step optional active'), 1)
            chip = html[html.index(' active"'):][:260]
            self.assertIn(P[i].split('. ', 1)[1], chip)
        for phase in ('Inputs', 'Run', 'Outputs'):
            self.assertIn(f'ws-phase">{phase}', md(at))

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
                self.assertIn('Next: ' + P[2], at.button(key='nav_next').label)
        self.assertEqual(seen, list(P))
        self.assertNotIn('nav_next', {b.key for b in at.button})          # last page
        at.button(key='nav_back').click().run()
        self.assertEqual(at.sidebar.radio[0].value, P[7])

    def test_next_button_names_its_destination(self):
        at = app()
        go(at, P[3])
        self.assertEqual(at.button(key='nav_next').label, f'Next: {P[4]} →')
        self.assertEqual(at.button(key='nav_back').label, f'← Back: {P[2]}')


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestPostRunSummary(unittest.TestCase):
    def test_before_a_run_the_page_says_where_results_will_appear(self):
        at = app()
        go(at, P[4])
        self.assertNotIn('Analysis complete', md(at))
        self.assertTrue(any('No results yet' in i.value for i in at.info))
        self.assertIn('Ready to run', md(at))
        self.assertFalse(at.button(key='run').disabled)
        self.assertNotIn('goto_results', {b.key for b in at.button})

    def test_not_ready_state_is_explained_and_run_is_disabled(self):
        at = app()
        at.session_state['ws'].deal_b['facilities'][0]['commitment'] = None
        go(at, P[4])
        self.assertIn('Not ready', md(at))
        self.assertTrue(at.button(key='run').disabled)

    def test_success_banner_and_compact_summary_use_the_real_numbers(self):
        at = ran(app())
        text = md(at)
        self.assertIn('Analysis complete', text)
        self.assertIn('5 Risk comparison', text)
        labels = {m.label: m.value for m in at.metric}
        for lab in ('Deal A default frequency', 'Deal B default frequency',
                    'Deal A expected loss (USD m)', 'Deal B expected loss (USD m)', 'Paths per structure'):
            self.assertIn(lab, labels)
        r = at.session_state['ws'].run
        rows = {x['metric']: x for x in report.summary_rows(r)}
        pdr = rows['Model-implied borrower default frequency']
        elr = rows['Borrower claim expected loss']
        self.assertEqual(labels['Deal A default frequency'], fmt.by_unit(pdr['deal_a'], pdr['unit']))
        self.assertEqual(labels['Deal B expected loss (USD m)'], fmt.by_unit(elr['deal_b'], elr['unit']))
        self.assertEqual(labels['Paths per structure'], '20')
        self.assertIn('Key difference', text)
        self.assertIn(fmt.by_unit(elr['difference'], elr['difference_unit'], True), text)

    def test_summary_keeps_the_partial_coverage_disclosure(self):
        at = ran(app())
        stmt = at.session_state['ws'].run.coverage['statement']
        self.assertIn(stmt, ' '.join(c.value for c in at.caption))

    def test_results_buttons_go_to_the_right_outputs(self):
        for key, page in (('goto_results', P[5]), ('goto_attr', P[6]), ('goto_audit', P[7])):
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
        go(at, P[4])
        self.assertNotIn('Analysis complete', md(at))
        self.assertIn('STALE', md(at))
        self.assertNotIn('download_report_run', {d.key for d in at.get('download_button')})
        self.assertNotIn('goto_results', {b.key for b in at.button})

    def test_a_refused_run_is_reported_as_failed_with_no_results(self):
        at = app()
        ws = at.session_state['ws']
        ws.settings.update(path_count=20, bootstrap_resamples=200)
        go(at, P[4])
        orig = ws.execute

        def boom(*a, **k):
            raise RuntimeError('synthetic backend refusal')
        ws.execute = boom
        at.button(key='run').click().run()
        ws.execute = orig
        text = md(at)
        self.assertIn('The run failed', text)
        self.assertIn('synthetic backend refusal', text)
        self.assertNotIn('Analysis complete', text)
        self.assertIsNone(ws.run)

    def test_home_shows_the_latest_results_after_a_run(self):
        at = ran(app())
        go(at, P[0])
        self.assertIn('Your latest results', {s.value for s in at.subheader})
        self.assertIn('goto_results', {b.key for b in at.button})

    def test_output_pages_keep_their_disclosures(self):
        at = ran(app())
        at.button(key='goto_results').click().run()
        self.assertTrue(any('EXECUTED FINANCING PROVISIONS ONLY' in w.value for w in at.warning))


if __name__ == '__main__':
    unittest.main()
