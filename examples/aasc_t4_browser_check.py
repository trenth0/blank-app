"""Browser verification of the AASC Tranche IV opt-in contractual evaluation (real Streamlit +
Chrome, synthetic data only).

Steps: restore a SYNTHETIC package (example forecast, explicit synthetic marginal approvals and an
APPROVED dependence specification over periods 1-3); generate an approved joint run in the Joint
dependence preview tab; open the Contractual evaluation (opt-in) tab: select the current approved
run, inspect the mapping, the excluded drivers, the contract and the complete baseline; the run
button is disabled until the terminal treatment is chosen; run the evaluation and the same-path
comparison of the two synthetic structures; inspect credit outputs, lender returns and one traced
path; download the evaluation record; edit an UNSELECTED forecast driver and see the record
become HISTORICAL and a new evaluation refused; restore the downloaded record (HISTORICAL); a
production page still renders.

Usage: python examples/aasc_t4_browser_check.py [outdir] [chrome-path]
"""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.join(os.path.dirname(__file__), '..')
sys.path.insert(0, os.path.abspath(ROOT))


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def synthetic_package(path):
    """SYNTHETIC example forecast with explicit synthetic approvals and a proposed dependence
    specification (built with the engine; nothing is approved automatically by the app)."""
    from credit_engine.aasc import joint as J
    from credit_engine.aasc import methods as M
    from workspace.aasc_state import AascWorkspace
    low, high = dict(bear=0.1, base=0.5, bull=0.9), dict(bear=0.9, base=0.5, bull=0.1)
    g = M.default_spec('bounded_piecewise_normal_quantile', support=dict(
        kind='lower', lower=-1.0, upper=None, basis='theoretical'))
    mg = M.default_spec('bounded_piecewise_normal_quantile', support=dict(
        kind='upper', lower=None, upper=1.0, basis='theoretical'))
    w = AascWorkspace()
    w.load_example('browser analyst')
    for p in (1, 2, 3):
        w.anchors.set('revenue_growth', p, low, 'browser analyst', 'synthetic', 'approved', spec=g)
        w.anchors.set('ebitda_margin', p, low, 'browser analyst', 'synthetic', 'approved',
                      spec=mg)
        w.anchors.set('reference_rate', p, high, 'browser analyst', 'synthetic', 'approved')
        w.anchors.set('cash_tax_rate', p, None, 'browser analyst', 'statutory', 'approved',
                      spec=M.default_spec('deterministic'))
    s = w.dependence_draft(['revenue_growth', 'ebitda_margin', 'reference_rate',
                            'cash_tax_rate'], [1, 2, 3])
    s['matrix'] = [[1, .5, -.3], [.5, 1, -.2], [-.3, -.2, 1]]
    prov = dict(source='analyst_judgment', confidence='medium', rationale='synthetic view')
    s['relationships'] = {k: dict(prov) for k in ('revenue_growth|ebitda_margin',
                                                  'revenue_growth|reference_rate',
                                                  'ebitda_margin|reference_rate')}
    s['independence_rationale'] = 'synthetic'
    s['persistence'] = dict(method='common_ar1', version=1, phi=0.5, source='analyst_judgment',
                            rationale='synthetic: deviations decay over about two years')
    w.record_dependence(s, 'browser analyst', 'synthetic browser approval', 'approved',
                       J.spec_fingerprint(s))
    json.dump(w.to_document(), open(path, 'w'))


def main(outdir='/tmp/aasc_t4_browser', chrome='/usr/bin/google-chrome'):
    from playwright.sync_api import sync_playwright
    os.makedirs(outdir, exist_ok=True)
    pkg_in = f'{outdir}/aasc_t4_synthetic_input.json'
    synthetic_package(pkg_in)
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

            def idle(timeout_ms=90000):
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
                return pg.inner_text('body').replace('\u2264', '<=').replace('\u2265', '>=')

            def tab(name):
                pg.get_by_role('tab', name=name, exact=True).first.click()
                pg.wait_for_timeout(1200)
                idle()

            def click(prefix):
                idle()
                key(prefix).locator('button').first.click()
                pg.wait_for_timeout(1000)
                idle()

            def pick(prefix, option):
                idle()
                key(prefix).locator('input').first.click()
                pg.keyboard.type(option, delay=15)
                pg.wait_for_timeout(500)
                pg.keyboard.press('Enter')
                pg.keyboard.press('Escape')
                idle()

            def fill(prefix, value):
                idle()
                el = key(prefix).locator('input').first
                el.fill(value)
                pg.keyboard.press('Enter')
                idle()

            def headers():
                """Column headers of every st.dataframe (drawn on a canvas; read from the grid's
                accessible header cells)."""
                idle()
                return ' '.join(pg.locator('[data-testid="stDataFrame"] [role="columnheader"]')
                                .all_inner_texts())

            def show_last_table():
                loc = pg.locator('[data-testid="stDataFrame"]:visible')
                if loc.count():
                    loc.last.scroll_into_view_if_needed()
                    pg.wait_for_timeout(600)

            def show_last_chart():
                loc = pg.locator('[data-testid="stVegaLiteChart"]:visible')
                if loc.count():
                    loc.last.scroll_into_view_if_needed()
                    pg.wait_for_timeout(800)

            def disabled(prefix):
                idle()
                return key(prefix).locator('button').first.is_disabled()

            pg.goto(f'http://127.0.0.1:{port}', wait_until='networkidle')
            pg.get_by_text('Credit Structuring Workspace').first.wait_for(timeout=30000)
            pg.get_by_label('Your name (recorded with every confirmation)').fill('browser analyst')
            pg.keyboard.press('Enter')
            idle()
            click('sidebar_aasc')
            click('aasc_example_0')
            tab('Provenance and versions')
            pg.locator('[class*="st-key-aasc_pkg_up"] input[type="file"]').first.set_input_files(
                pkg_in)
            idle()
            click('aasc_pkg_restore_')
            say(f'C1 synthetic package restored (APPROVED dependence specification) = '
                f'{"Restored: the file is self-consistent" in text()}; exceptions {exceptions()}')
            tab('Contractual evaluation (opt-in)')
            t = text()
            say(f'C2 before any run: no current approved run, nothing executable = '
                f'{"No CURRENT approved run" in t}')
            shot('C2_no_run')
            tab('Joint dependence preview')
            for name in ('Revenue growth', 'EBITDA margin', 'Reference rate', 'Cash tax rate'):
                pick('aasc_dep_s_drivers', name)
            click('aasc_dep_build_')
            pick('aasc_dep_s_n', '500')
            click('aasc_dep_gen_')
            t = text()
            say(f'C3 approved joint run generated (CURRENT) = {"CURRENT: an intact approved run" in t}')
            tab('Contractual evaluation (opt-in)')
            t = text()
            say('C4 opt-in notice, mapping, exclusions, contract and baseline shown = '
                + str(all(x in t for x in ('OPT-IN AASC CONTRACTUAL EVALUATION', '2. Mapping',
                                           '3. Excluded drivers', '4. Contract',
                                           '5. Financial baseline',
                                           'Baseline complete and bound'))))
            say(f'C5 run buttons disabled until the terminal treatment is chosen = '
                f'{disabled("aasc_t4_go") and disabled("aasc_t4_go2")}')
            shot('C4_mapping_contract_baseline')
            pg.get_by_text('book_value_at_horizon', exact=True).first.click()
            idle()
            key('aasc_t4_use_d').locator('label').first.click()
            idle()
            key('aasc_t4_use_h').locator('label').first.click()
            idle()
            t0 = time.time()
            click('aasc_t4_go2')
            idle(300000)
            t = text()
            say(f'C6 evaluation + same-path comparison rendered in {time.time() - t0:.1f} s: '
                + str(all(x in t for x in ('CURRENT evaluation', '7. Credit outputs',
                                           '8. Lender cash flows', 'IRR of the mean cash flows',
                                           'Expected NPV', 'P(IRR < hurdle', '9. Two structures',
                                           'CURRENT comparison', 'UNCONDITIONAL return'))))
            say(f'C7 validation caption (reconciliation passed, parity identical) = '
                f'{"Deterministic reconciliation: passed" in t and "paths identical" in t}; '
                f'exceptions {exceptions()}')
            shot('C6_results')
            for label, name in (('7. Credit outputs', 'C6b_credit_outputs'),
                                ('8. Lender cash flows', 'C6c_lender_returns')):
                pg.get_by_text(label).first.scroll_into_view_if_needed()
                pg.wait_for_timeout(700)
                shot(name)
            pg.get_by_text('9. Two structures').first.scroll_into_view_if_needed()
            pg.wait_for_timeout(700)
            shot('C7_comparison')
            with pg.expect_download() as dl:
                key('aasc_t4_dl').locator('button').first.click()
            rec_path = f'{outdir}/aasc_t4_record.json'
            dl.value.save_as(rec_path)
            doc = json.load(open(rec_path))
            say(f'C8 record downloaded: id {doc["evaluation_id"][:16]}, paths {len(doc["paths"])}, '
                f'status {doc["results"]["status"]}, synthetic notice = '
                f'{"SYNTHETIC" in doc["notice"]}')
            def fill_exact(k, value):
                el = pg.locator(f'.st-key-{k} input').first
                el.fill(value)
                pg.keyboard.press('Enter')
                idle()
            fill_exact('aasc_t4_d', '0.05')
            t = text()
            say(f'C8b after changing the displayed discount rate the shown evaluation and the '
                f'comparison are HISTORICAL = {"HISTORICAL evaluation" in t and "HISTORICAL comparison" in t and "settings" in t}')
            shot('C8b_settings_changed_historical')
            fill_exact('aasc_t4_d', '0.08')
            t = text()
            say(f'C8c restoring the evaluated settings makes them CURRENT again = '
                f'{"CURRENT evaluation" in t and "CURRENT comparison" in t}')
            pg.get_by_text('unresolved', exact=True).first.click()
            idle()
            click('aasc_t4_go')
            idle(300000)
            t = text()
            say(f'C8d unresolved terminal treatment: CONDITIONAL return statistics labelled, '
                f'unavailable figures explained = {"CONDITIONAL return statistics" in t}; '
                f'exceptions {exceptions()}')
            pg.get_by_text('CONDITIONAL return statistics').first.scroll_into_view_if_needed()
            pg.wait_for_timeout(700)
            shot('C8d_conditional_returns')
            tab('Forecast')
            pg.locator('details').filter(has_text='Edit one value').first.locator(
                'summary').click()
            idle()
            pick('aasc_s_e_driver', 'Tax D&A')
            pick('aasc_s_e_period', 'Y2')
            pick('aasc_s_e_scenario', 'Base')
            fill('aasc_e_value_', '0.06')
            fill('aasc_e_reason_', 'browser check: unselected driver revised')
            click('aasc_e_save_')
            tab('Contractual evaluation (opt-in)')
            t = text()
            say(f'C9 after an edit of an UNSELECTED driver the shown evaluation is HISTORICAL = '
                f'{"HISTORICAL evaluation" in t and "forecast changed" in t}')
            shot('C9_historical')
            if not disabled('aasc_t4_go'):
                click('aasc_t4_go')
                t = text()
                say(f'C10 a new evaluation is refused (strict same-snapshot policy) = '
                    f'{"forecast has changed since the run" in t or "baseline forecast" in t or "not executable" in t}')
            else:
                say(f'C10 a new evaluation is refused: run buttons disabled and the strict-policy '
                    f'reason shown = {"strict policy" in t and "forecast has changed since this run" in t}')
            pg.locator('[class*="st-key-aasc_t4_up"] input[type="file"]').first.set_input_files(
                rec_path)
            idle()
            t = text()
            say(f'C11 restored record validated by replay and shown as HISTORICAL = '
                f'{"HISTORICAL record" in t and "Validated by replaying" in t}')
            pg.get_by_text('HISTORICAL record').first.scroll_into_view_if_needed()
            pg.wait_for_timeout(600)
            shot('C11_restored')
            pg.get_by_text('2. Operating forecast').first.click()
            idle()
            say(f'C12 a production workflow page renders afterwards; exception banners '
                f'{exceptions()}')
            shot('C12_production_page')
            b.close()
    finally:
        proc.terminate()
        proc.wait(timeout=20)
    open(f'{outdir}/browser_log.txt', 'w').write('\n'.join(log) + '\n')
    return log


if __name__ == '__main__':
    main(*sys.argv[1:])
