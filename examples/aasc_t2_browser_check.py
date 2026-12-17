"""Browser verification of the AASC Tranche II calibration workflows (real Streamlit + Chrome).

Steps: Student-t method needs an explicit nu and source; approval; an unsaved nu change shown as
UNSAVED DRAFT; tail-shape comparison (nothing saved); a bounded driver refused for the unbounded
method and calibrated with the bounded method (numerical moments labelled); deterministic
treatment as a point mass; unweighted stress scenario and severe threshold; package download and
restore keep the approved specification; a production page still renders.

Usage: python examples/aasc_t2_browser_check.py [outdir] [chrome-path]
"""
import os
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.join(os.path.dirname(__file__), '..')


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def main(outdir='/tmp/aasc_t2_browser', chrome='/usr/bin/google-chrome'):
    from playwright.sync_api import sync_playwright
    os.makedirs(outdir, exist_ok=True)
    port = free_port()
    proc = subprocess.Popen([sys.executable, '-m', 'streamlit', 'run', 'streamlit_app.py',
                             '--server.headless=true', f'--server.port={port}',
                             '--browser.gatherUsageStats=false'], cwd=ROOT,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    log = []

    def say(msg):
        log.append(msg)
        print(msg, flush=True)

    try:
        for _ in range(60):
            try:
                if urllib.request.urlopen(f'http://127.0.0.1:{port}/_stcore/health',
                                          timeout=2).read() == b'ok':
                    break
            except Exception:
                time.sleep(1)
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=chrome, headless=True)
            ctx = b.new_context(viewport=dict(width=1500, height=1000), accept_downloads=True)
            pg = ctx.new_page()

            def exceptions():
                return pg.locator('[data-testid="stException"]').count()

            def shot(name):
                pg.screenshot(path=f'{outdir}/{name}.png', full_page=True)

            def key(prefix):
                return pg.locator(f'[class*="st-key-{prefix}"]').first

            def idle(timeout_ms=60000):
                """Wait until Streamlit has finished re-running (no status widget)."""
                pg.wait_for_timeout(400)
                waited = 0
                while waited < timeout_ms:
                    if pg.locator('[data-testid="stStatusWidget"]').count() == 0:
                        pg.wait_for_timeout(300)
                        if pg.locator('[data-testid="stStatusWidget"]').count() == 0:
                            return
                    pg.wait_for_timeout(250)
                    waited += 250

            def text():
                idle()
                # Streamlit renders '<=' / '>=' as typographic symbols; normalise for the checks
                return pg.inner_text('body').replace('\u2264', '<=').replace('\u2265', '>=')

            def open_edit_expander():
                d = pg.locator('details').filter(has_text='Edit one value')
                if not d.first.evaluate('e => e.open'):
                    d.first.locator('summary').click()
                pg.wait_for_timeout(800)

            def ensure_checked(prefix):
                box = key(prefix)
                idle()
                if not box.locator('input').first.is_checked():
                    box.locator('label').first.click()
                    idle()

            def tab(name):
                pg.get_by_role('tab', name=name).click()
                pg.wait_for_timeout(1200)

            def click(prefix, wait=2500):
                idle()
                key(prefix).locator('button').first.click()
                pg.wait_for_timeout(min(wait, 1000))
                idle()

            def pick(prefix, option):
                idle()
                sel = key(prefix)
                sel.locator('input').first.click()
                pg.keyboard.type(option, delay=15)
                pg.wait_for_timeout(500)
                pg.keyboard.press('Enter')
                idle()

            def chart_shot(name, nth=0, text_=None):
                idle()
                loc = (pg.locator('details').filter(has_text=text_).first.locator(
                    '[data-testid="stVegaLiteChart"]') if text_ else
                    pg.locator('[data-testid="stVegaLiteChart"]'))
                if loc.count() > nth:
                    loc.nth(nth).scroll_into_view_if_needed()
                    pg.wait_for_timeout(800)
                    shot(name)
                    return True
                return False

            def fill(prefix, value, textarea=False):
                idle()
                el = key(prefix).locator('textarea' if textarea else 'input').first
                el.fill(value)
                pg.keyboard.press('Control+Enter' if textarea else 'Enter')
                idle()

            def open_expander(text_):
                idle()
                d = pg.locator('details').filter(has_text=text_).first
                if not d.evaluate('e => e.open'):
                    d.locator('summary').click()
                idle()

            pg.goto(f'http://127.0.0.1:{port}', wait_until='networkidle')
            pg.get_by_text('Credit Structuring Workspace').first.wait_for(timeout=30000)
            pg.get_by_label('Your name (recorded with every confirmation)').fill('browser analyst')
            pg.keyboard.press('Enter')
            idle()
            click('home_aasc')
            click('aasc_example_', 3000)
            tab('Calibration preview')
            pick('aasc_s_c_driver', 'Revenue growth')
            pick('aasc_meth_', 'Student-t')
            t = text()
            say('T1 Student-t selected without nu: refused with "nu must be stated" and no default '
                f'= {"degrees of freedom (nu) must be stated" in t}; exception banners {exceptions()}')
            shot('T1_student_t_needs_nu')
            fill('aasc_nu_', '5')
            fill('aasc_nusrc_', 'synthetic downturn study')
            fill('aasc_why_', 'heavier tails than normal for software churn shocks', True)
            click('aasc_save_approved', 3000)
            t = text()
            say('T2 approved Student-t nu 5: "Approved calibration" = '
                f'{"Approved calibration" in t}; saved record names nu 5 = '
                f'{"Saved calibration: approved" in t and "nu 5" in t}; quantile table P0.1..P99.9 '
                f'shown = {"P0.1" in t and "P99.9" in t}; exception banners {exceptions()}')
            shot('T2_student_t_approved')
            say(f'T2c density and cumulative charts rendered = {chart_shot("T2c_student_t_charts")}')
            t = text()
            say('R05a approved unbounded Student-t growth is shown NOT ELIGIBLE for future joint '
                'simulation (probability outside the hard domain), separately from approval = '
                f'{"NOT ELIGIBLE for future joint or production simulation" in t and "outside the hard economic domain" in t and "Approved calibration" in t}'
                f'; hard / schema / practical bounds shown = {"Hard economic domain" in t and "schema validation bounds" in t}')
            shot('R05a_ineligible_but_approved')
            fill('aasc_nu_', '3')
            t = text()
            say(f'T3 nu changed to 3 without saving: "UNSAVED DRAFT" = {"UNSAVED DRAFT" in t}; '
                f'no "Approved calibration" label = {"Approved calibration" not in t}; saved '
                f'record still approved = {"Saved calibration: approved" in t}')
            shot('T3_unsaved_nu_draft')
            fill('aasc_nu_', '5')
            t = text()
            say(f'T3b nu back to the saved 5: approved label back = {"Approved calibration" in t}')
            open_expander('Calibration sensitivity')
            click('aasc_alt_tails_', 3000)
            t = text()
            say('T4 tail-shape alternatives (nu 30, 10, 5, 3) compared with the saved record, '
                f'nothing saved: "Held fixed" shown = {"Held fixed" in t}; "no specification is '
                f'weighted" = {"no specification is weighted" in t}; exception banners {exceptions()}')
            shot('T4_tail_comparison')
            say('R04a several changed assumptions flagged in the comparison = '
                f'{"several assumptions changed together" in t}; economic direction stated = '
                f'{"lower is adverse" in t}')
            say(f'T4c quantile-function comparison chart rendered = '
                f'{chart_shot("T4c_tail_comparison_chart", 0, "Calibration sensitivity")}')
            pick('aasc_s_c_driver', 'Customer')
            t = text()
            say('T5 customer retention with the default unbounded method: refused, pointing to '
                f'the bounded method = {"REFUSED BOUNDED" in t and "bounded method" in t}')
            shot('T5_bounded_driver_refused')
            pick('aasc_meth_', 'Bounded')
            fill('aasc_why_', 'gross retention is a fraction in (0, 1)', True)
            click('aasc_save_approved', 3000)
            t = text()
            say('T6 bounded method approved on theoretical support (0, 1): approved = '
                f'{"Approved calibration" in t}; numerical moments labelled with error estimate = '
                f'{"Quadrature error ESTIMATE" in t and "Rigorous omitted-tail bound" in t}; exception banners {exceptions()}')
            shot('T6_bounded_approved')
            say(f'T6c bounded density chart rendered = {chart_shot("T6c_bounded_charts")}')
            t = text()
            say(f'R05b bounded retention approved and ELIGIBLE = '
                f'{"is ELIGIBLE for future joint simulation" in t}')
            open_expander('Calibration sensitivity')
            dis = key('aasc_alt_tails_').locator('button').first.is_disabled()
            t = text()
            say(f'R04b tail-shape alternatives unavailable for the bounded method (button disabled, '
                f'reason shown) = {dis} / {"no tail-shape alternative with the same support" in t}')
            shot('R04b_no_same_support_tail_alternative')
            pick('aasc_s_c_driver', 'Cash tax')
            pick('aasc_meth_', 'Deterministic')
            t = text()
            say(f'T7 deterministic cash tax rate: point mass shown, no density = {"Point mass" in t}')
            fill('aasc_why_', 'statutory rate; no dispersion intended', True)
            click('aasc_save_approved', 3000)
            t = text()
            say(f'T7b deterministic treatment approved = {"Saved calibration: approved" in t}')
            fill('aasc_s_thr_cash_tax_rate_1', '0.21')
            t = text()
            say('R01a threshold exactly at the deterministic value 0.21: P(X <= 0.21) = 100% and '
                'P(X > 0.21) = 0 with the conditional average undefined = '
                f'{"X <= 0.21: probability 100.000%" in t and "X > 0.21 (adverse side): probability 0.000%" in t and "average beyond undefined" in t}')
            shot('R01a_point_mass_threshold')
            shot('T7_deterministic')
            pick('aasc_s_c_driver', 'Revenue growth')
            fill('aasc_stress_', 'pandemic shock: -0.35', True)
            fill('aasc_s_thr_revenue_growth_1', '-0.2')
            t = text()
            say('T8 stress scenario listed without a probability and severe threshold with '
                f'conditional average = {"pandemic shock -0.35" in t and "(adverse side): probability" in t and "average beyond" in t}'
                f'; changing the stress list makes the screen a draft = {"UNSAVED DRAFT" in t}')
            shot('T8_stress_and_threshold')
            fill('aasc_stress_', 'pandemic shock: -0.35\nnot a valid line', True)
            t = text()
            say('R04c an unreadable stress line while an approved record exists: "INVALID DRAFT" '
                f'shown = {"INVALID DRAFT" in t}; no "Approved calibration" label = '
                f'{"Approved calibration" not in t}; approve disabled = '
                f'{key("aasc_save_approved").locator("button").first.is_disabled()}')
            shot('R04c_invalid_draft')
            fill('aasc_stress_', 'impossible: -1.5', True)
            t = text()
            say(f'R05c a stress value below -100% growth is labelled INFEASIBLE = '
                f'{"INFEASIBLE" in t}')
            fill('aasc_stress_', '', True)
            pick('aasc_s_c_driver', 'Reference')
            fill('aasc_why_', 'higher rates are adverse', True)
            click('aasc_save_approved', 3000)
            open_expander('Calibration sensitivity')
            t = text()
            say('R04d reference rate (higher is adverse) approved; comparison states the economic '
                f'direction = {"higher is adverse: P(X > bear) and P(X <= bull)" in t}; exception '
                f'banners {exceptions()}')
            shot('R04d_higher_is_adverse')
            pick('aasc_s_c_driver', 'Revenue growth')
            tab('Provenance and versions')
            with pg.expect_download() as dl:
                key('aasc_dl_pkg_').locator('button').first.click()
            pkg = f'{outdir}/aasc_t2_package.json'
            dl.value.save_as(pkg)
            fmt = 'AASC-WORKSPACE-PACKAGE-4' in open(pkg).read()
            say(f'T9 package downloaded ({os.path.getsize(pkg)} bytes), current format 4 = {fmt}')
            pg.locator('input[type="file"]').last.set_input_files(pkg)
            idle()
            click('aasc_pkg_restore_', 3000)
            tab('Calibration preview')
            pick('aasc_s_c_driver', 'Revenue growth')
            t = text()
            say('T9b after restore, revenue growth still shows the approved Student-t nu 5 = '
                f'{"Saved calibration: approved" in t and "nu 5" in t}; exception banners '
                f'{exceptions()}')
            shot('T9_restored')
            pg.get_by_text('2. Operating forecast').first.click()
            idle()
            say(f'T10 a production workflow page renders afterwards; exception banners '
                f'{exceptions()}')
            shot('T10_production_page')
            b.close()
    finally:
        proc.terminate()
        proc.wait(timeout=20)
    open(f'{outdir}/browser_log.txt', 'w').write('\n'.join(log) + '\n')
    return log


if __name__ == '__main__':
    main(*sys.argv[1:])
