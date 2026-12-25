"""Real-browser check of the AASC Tranche V-B review corrections AASC-VB-R01..R05 (synthetic data
only; Streamlit + headless Chrome).

Steps:
- R03 malformed matrix text (scalar, string, object, numeric strings, booleans, explicit null,
  invalid JSON): typed refusal, no exception, run button disabled.
- R05 historical transitions: a CURRENT attribution stays visible, read-only and HISTORICAL after
  a settings change; after switching back the reset inputs make it HISTORICAL until the same
  inputs are re-entered (CURRENT); after saving and re-evaluating it is not shown under the new
  evaluation and is shown HISTORICAL when the saved copy is selected; after a workspace restore it
  is shown HISTORICAL; new calculations are disabled whenever the reference is not the CURRENT
  latest evaluation.
- Partial evidence: extreme reference-rate percentiles give infeasible coalitions; the feasibility
  evidence is shown without Shapley values and the issued artifact downloads (integrity digest).
- R01 extreme numerical input: discount rate -0.9999 (NPVs ~1e20); the attribution completes and
  the downloaded JSON contains no NaN or infinity.
Withdrawal of the dependence approval has no UI control; it is covered by the AppTest and API tests.

Usage: python examples/aasc_t5b_review_browser_check.py [outdir] [chrome-path]
"""
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.join(os.path.dirname(__file__), '..')
sys.path.insert(0, os.path.abspath(ROOT))
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def main(outdir='/tmp/aasc_t5b_review_browser', chrome='/usr/bin/google-chrome'):
    from playwright.sync_api import sync_playwright
    from aasc_t4_browser_check import synthetic_package
    os.makedirs(outdir, exist_ok=True)
    pkg_in = f'{outdir}/synthetic_input.json'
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
        open(f'{outdir}/browser_log.txt', 'w').write('\n'.join(log) + '\n')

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
                pg.wait_for_timeout(1500)
                pg.screenshot(path=f'{outdir}/{name}.png', full_page=False)

            def key(k):
                if k.startswith(('aasc_t5_', 'aasc_t4_', 'aasc_t5b_')):
                    return pg.locator(f'.st-key-{k}').first
                return pg.locator(f'[class*="st-key-{k}"]').first

            def idle(timeout_ms=300000):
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
                return pg.inner_text('body')

            def tab(name):
                pg.get_by_role('tab', name=name, exact=True).first.click()
                pg.wait_for_timeout(1200)
                idle()

            def click(k, timeout_ms=300000):
                idle()
                key(k).locator('button').first.click()
                pg.wait_for_timeout(1000)
                idle(timeout_ms)

            def pick(k, option):
                idle()
                key(k).locator('input').first.click()
                pg.keyboard.type(option, delay=15)
                pg.wait_for_timeout(500)
                pg.keyboard.press('Enter')
                pg.keyboard.press('Escape')
                idle()

            def fill(k, value):
                idle()
                key(k).locator('input').first.fill(value)
                pg.keyboard.press('Enter')
                idle()

            def scroll_to(txt):
                loc = pg.get_by_text(txt).locator('visible=true')
                if loc.count():
                    loc.first.scroll_into_view_if_needed()
                    pg.wait_for_timeout(900)

            def restore(path, timeout_ms=300000):
                tab('Provenance and versions')
                pg.locator('[class*="st-key-aasc_pkg_up"] input[type="file"]').first \
                    .set_input_files(path)
                idle()
                t0 = time.time()
                click('aasc_pkg_restore_', timeout_ms)
                return time.time() - t0

            def download(name):
                tab('Provenance and versions')
                with pg.expect_download() as dl:
                    key('aasc_dl_pkg').locator('button').first.click()
                out = f'{outdir}/{name}'
                dl.value.save_as(out)
                return out

            def run(n):
                tab('Joint dependence preview')
                for name in ('Revenue growth', 'EBITDA margin', 'Reference rate', 'Cash tax rate'):
                    if name in key('aasc_dep_s_drivers').inner_text():
                        continue                      # already selected (kept across a restore)
                    pick('aasc_dep_s_drivers', name)
                pg.keyboard.press('Escape')
                click('aasc_dep_build_')
                pick('aasc_dep_s_n', str(n))
                click('aasc_dep_gen_')

            def ensure_settings():
                # Streamlit drops the state of widgets that were not drawn in a run (after a
                # restore the evaluation tab has no current run), so set them again when needed
                if key('aasc_t4_go').locator('button').first.is_disabled():
                    pg.get_by_text('book_value_at_horizon', exact=True).first.click()
                    idle()
                for cb in ('aasc_t4_use_d', 'aasc_t4_use_h'):
                    if not key(cb).locator('input').first.is_checked():
                        key(cb).locator('label').first.click()
                        idle()

            def evaluate(structure=None):
                tab('Contractual evaluation (opt-in)')
                if structure:
                    pick('aasc_t4_contract', structure)
                ensure_settings()
                click('aasc_t4_go')

            def check(k):
                idle()
                if not key(k).locator('input').first.is_checked():
                    key(k).locator('label').first.click()
                    idle()

            def sizes(t):
                cur = re.search(r'current package [0-9.]+ MiB \(([0-9,]+) bytes\)', t)
                return cur.group(1) if cur else None

            def strict_json(path):
                def bad(x):
                    raise ValueError(f'non-finite JSON constant {x}')
                return json.load(open(path), parse_constant=bad)

            def download_att(name):
                with pg.expect_download() as dl:
                    key('aasc_t5b_download').locator('button').first.click()
                out = f'{outdir}/{name}'
                dl.value.save_as(out)
                return strict_json(out)

            def run_disabled():
                loc = key('aasc_t5b_run')
                return pg.locator('.st-key-aasc_t5b_run').count() == 0 or \
                    loc.locator('button').first.is_disabled()

            def status_line(t):
                m = re.search(r'Comprehensive attribution status: ([A-Z]+)', t)
                return m.group(1) if m else None

            def phi_inputs(v='0.700'):
                check('aasc_t5b_optin')
                check('aasc_t5b_use_phi')
                fill('aasc_t5b_phi', v)

            def set_matrix(txt):
                idle()
                ta = key('aasc_t5b_matrix').locator('textarea').first
                ta.fill(txt)
                pg.keyboard.press('Control+Enter')
                pg.wait_for_timeout(600)
                idle()

            pg.goto(f'http://127.0.0.1:{port}', wait_until='networkidle')
            pg.get_by_text('Credit Structuring Workspace').first.wait_for(timeout=30000)
            pg.get_by_label('Your name (recorded with every confirmation)').fill('browser analyst')
            pg.keyboard.press('Enter')
            idle()
            click('sidebar_aasc')
            click('aasc_example_0')
            restore(pkg_in)
            run(2000)
            evaluate('Shipped synthetic financing')
            tab('Underwriting dashboard (opt-in)')
            scroll_to('9. Comprehensive attribution')
            check('aasc_t5b_optin')
            # ---- R03 malformed matrix text
            for txt, needle in (('1', 'matrix'), ('"x"', 'matrix'), ('{"a": 1}', 'matrix'),
                                ('[[1, "0.5", -0.2], [0.5, 1, 0], [-0.2, 0, 1]]', 'real number'),
                                ('[[true, 0.5, -0.2], [0.5, 1, 0], [-0.2, 0, 1]]', 'matrix'),
                                ('null', 'null'), ('[1, 2', 'not valid JSON')):
                set_matrix(txt)
                t = text()
                say(f'R03 matrix {txt!r}: refused = {"refused" in t}, names "{needle}" = '
                    f'{needle in t}, run disabled = {run_disabled()}, exceptions {exceptions()}')
                if txt in ('1', 'null'):
                    scroll_to('the counterfactual inputs are refused')
                    shot(f'r03_matrix_{"scalar" if txt == "1" else "null"}')
            set_matrix('')
            # ---- CURRENT attribution
            phi_inputs()
            click('aasc_t5b_run', 900000)
            t = text()
            say(f'R05 baseline: status {status_line(t)}; reconciliation shown = '
                f'{"Reconciliation passed" in t}; exceptions {exceptions()}')
            # ---- settings change and back
            tab('Contractual evaluation (opt-in)')
            key('aasc_t4_use_h').locator('label').first.click()
            idle()
            tab('Underwriting dashboard (opt-in)')
            t = text()
            say(f'R05 settings changed: status {status_line(t)}; names settings = '
                f'{"settings" in t}; result still shown = {"Reconciliation passed" in t}; new '
                f'calculations disabled = {run_disabled()} ("disabled" notice = '
                f'{"New comprehensive attributions are disabled" in t}); exceptions {exceptions()}')
            scroll_to('Comprehensive attribution status')
            shot('r05_historical_after_settings_change')
            tab('Contractual evaluation (opt-in)')
            key('aasc_t4_use_h').locator('label').first.click()
            idle()
            tab('Underwriting dashboard (opt-in)')
            t = text()
            say(f'R05 settings restored: status {status_line(t)} (inputs were reset while not '
                f'drawn; names the counterfactual specification = '
                f'{"counterfactual specification" in t})')
            phi_inputs()
            t = text()
            say(f'R05 same inputs re-entered: status {status_line(t)}; exceptions {exceptions()}')
            # ---- save, re-evaluate, select the saved copy
            click('aasc_t5_save')
            tab('Contractual evaluation (opt-in)')
            key('aasc_t4_use_h').locator('label').first.click()
            idle()
            click('aasc_t4_go')
            tab('Underwriting dashboard (opt-in)')
            t = text()
            say(f'R05 new latest evaluation: attribution not shown = '
                f'{status_line(t) is None and "Reconciliation passed" not in t}; "not displayed '
                f'under this evaluation" = {"not displayed under this evaluation" in t}')
            pick('aasc_t5_view', 'saved')
            t = text()
            say(f'R05 saved copy selected: status {status_line(t)}; result shown = '
                f'{"Reconciliation passed" in t}; new calculations disabled = {run_disabled()}; '
                f'exceptions {exceptions()}')
            scroll_to('Comprehensive attribution status')
            shot('r05_historical_saved_copy')
            pick('aasc_t5_view', 'latest')
            # ---- partial evidence (latest evaluation, current)
            scroll_to('9. Comprehensive attribution')
            check('aasc_t5b_optin')
            check('aasc_t5b_m_reference_rate')
            for sc, v in (('bear', '0.900'), ('base', '0.500'), ('bull', '0.499')):
                fill(f'aasc_t5b_p_reference_rate_{sc}', v)
            click('aasc_t5b_run', 900000)
            t = text()
            att = download_att('partial_attribution.json')
            say(f'Partial: "No exact Shapley attribution" = {"No exact Shapley attribution" in t};'
                f' reconciliation shown = {"Reconciliation passed" in t}; JSON status '
                f'{att["status"]}, shapley {att["shapley"]}, infeasible '
                f'{len(att["infeasible"])}/{att["coalitions_total"]}, integrity digest '
                f'{att["integrity"]["digest"][:12]}; exceptions {exceptions()}')
            scroll_to('No exact Shapley attribution')
            shot('partial_evidence')
            # ---- extreme discount rate
            tab('Contractual evaluation (opt-in)')
            fill('aasc_t4_d', '-0.9999')
            click('aasc_t4_go')
            tab('Underwriting dashboard (opt-in)')
            scroll_to('9. Comprehensive attribution')
            key('aasc_t5b_m_reference_rate').locator('label').first.click() \
                if key('aasc_t5b_m_reference_rate').locator('input').first.is_checked() else None
            idle()
            phi_inputs()
            click('aasc_t5b_run', 900000)
            t = text()
            att = download_att('extreme_discount_attribution.json')
            npv = att['shapley']['lender_expected_npv']
            say(f'R01 discount -0.9999: status {status_line(t)}; JSON finite (strict parse) = '
                f'True; NPV reference {npv.get("reference_value")!r} target '
                f'{npv.get("target_value")!r} residual {npv.get("residual")!r} scaling '
                f'{npv.get("scaling")!r} reason {npv.get("reason")!r}; exceptions {exceptions()}')
            scroll_to('Expected lender NPV (USD m): contribution waterfall')
            shot('r01_extreme_discount_npv')
            # ---- workspace replacement
            restore(pkg_in)
            tab('Underwriting dashboard (opt-in)')
            t = text()
            say(f'R05 after workspace restore: status {status_line(t)}; result shown = '
                f'{"Reconciliation passed" in t}; new calculations disabled = {run_disabled()}; '
                f'exceptions {exceptions()}')
            scroll_to('Comprehensive attribution status')
            shot('r05_historical_after_workspace_restore')
            b.close()
    finally:
        proc.terminate()
        proc.wait(timeout=30)


if __name__ == '__main__':
    main(*sys.argv[1:])
