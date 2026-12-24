"""Real-browser check of AASC Tranche V-B (synthetic data only): the opt-in comprehensive exact
Shapley attribution (dashboard section 9) and the two V-A presentation corrections.

Streamlit + Chrome. Steps:
- setup: restore the synthetic package, generate a 2,000-path run, evaluate the shipped synthetic
  financing (CURRENT latest evaluation).
- fix (a): add a spread edit, compare on the same paths (CURRENT comparison); change the edits:
  the earlier comparison is HISTORICAL with "term-sheet edits changed".
- fix (b): the section 7 "current package" size equals the Provenance tab package size, before
  and after saving the evaluation (the same-count replacement case is covered by AppTest).
- section 9: the run button is disabled before the opt-in; opt in, alternative phi 0.7, a
  revenue_growth marginal and the section 5 edits as financing players; run: CURRENT, coalition
  feasibility, waterfalls, reconciliation passed, standard errors, not-causal notice; download
  the JSON and check it; change phi to 0.6: HISTORICAL naming the counterfactual specification.

Usage: python examples/aasc_t5b_browser_check.py [outdir] [chrome-path]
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


def main(outdir='/tmp/aasc_t5b_browser', chrome='/usr/bin/google-chrome'):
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
            # ---- fix (a)
            pick('aasc_t5_edit_facility', 'first_lien_tl')
            pick('aasc_t5_edit_field', 'interest/cash_spread')
            fill('aasc_t5_edit_value', '0.0600')
            click('aasc_t5_edit_add')
            click('aasc_t5_compare')
            t = text()
            say(f'A1 comparison after compare: CURRENT = {"CURRENT comparison" in t}; '
                f'exceptions {exceptions()}')
            fill('aasc_t5_edit_value', '0.0700')
            click('aasc_t5_edit_add')
            t = text()
            say(f'A2 after the edits changed: HISTORICAL = {"HISTORICAL comparison" in t}; '
                f'reason "term-sheet edits changed" = {"term-sheet edits changed" in t}; '
                f'no CURRENT comparison = {"CURRENT comparison" not in t}; '
                f'exceptions {exceptions()}')
            scroll_to('HISTORICAL comparison')
            shot('a_comparison_historical_after_edit_change')
            # ---- fix (b)
            s7 = sizes(text())
            tab('Provenance and versions')
            m = re.search(r'Package [0-9.]+ MiB \(([0-9,]+) bytes\)', text())
            say(f'B1 section 7 current package {s7} bytes; Provenance package '
                f'{m.group(1) if m else None} bytes; equal = {bool(m) and s7 == m.group(1)}')
            tab('Underwriting dashboard (opt-in)')
            click('aasc_t5_save')
            tab('Underwriting dashboard (opt-in)')
            s7b = sizes(text())
            tab('Provenance and versions')
            m = re.search(r'Package [0-9.]+ MiB \(([0-9,]+) bytes\)', text())
            say(f'B2 after saving: section 7 {s7b} bytes; Provenance {m.group(1) if m else None}'
                f' bytes; equal = {bool(m) and s7b == m.group(1)}; changed = {s7b != s7}')
            tab('Underwriting dashboard (opt-in)')
            pick('aasc_t5_view', 'latest')
            # ---- section 9 (one financing edit: two edits of the same term are conflicting
            # players and are refused)
            click('aasc_t5_edit_clear')
            fill('aasc_t5_edit_value', '0.0600')
            click('aasc_t5_edit_add')
            scroll_to('9. Comprehensive attribution')
            dis = key('aasc_t5b_run').locator('button').first.is_disabled()
            say(f'C1 run button disabled before opt-in = {dis}')
            check('aasc_t5b_optin')
            check('aasc_t5b_use_phi')
            fill('aasc_t5b_phi', '0.700')
            check('aasc_t5b_m_revenue_growth')
            check('aasc_t5b_use_fin')
            t0 = time.time()
            click('aasc_t5b_run', 900000)
            secs = time.time() - t0
            t = text()
            say(f'C2 comprehensive attribution in {secs:.1f} s: '
                + ', '.join(f'{n} = {n in t}' for n in (
                    'Comprehensive attribution status: CURRENT', 'SENSITIVITY COUNTERFACTUAL',
                    'Coalition feasibility', 'Reconciliation passed', 'standard error',
                    'one-at-a-time', 'not causal', 'NOT attributed'))
                + f'; exceptions {exceptions()}')
            errs = [e.inner_text()[:400] for e in pg.locator('[data-testid="stAlert"]').all()
                    if 'refused' in e.inner_text() or 'FAILED' in e.inner_text()]
            say(f'C2 refusal / failure banners: {errs or "none"}')
            scroll_to('Comprehensive attribution status')
            shot('c_status_players_feasibility')
            scroll_to('Lender expected loss (USD m): contribution waterfall')
            shot('c_waterfall_lender_el')
            scroll_to('Reconciliation passed')
            shot('c_reconciliation')
            with pg.expect_download() as dl:
                key('aasc_t5b_download').locator('button').first.click()
            out = f'{outdir}/comprehensive_attribution.json'
            dl.value.save_as(out)
            att = json.load(open(out))
            el = att['shapley']['lender_expected_loss']
            say(f'C3 JSON: format {att["format"]}, label {att["label"]}, status {att["status"]}, '
                f'players {[p["id"] for p in att["players"]]}, coalitions '
                f'{att["coalitions_feasible"]}/{att["coalitions_total"]}, path evaluations '
                f'{att["budget"]["path_evaluations"]}, lender EL {el["reference_value"]:.6f} -> '
                f'{el["target_value"]:.6f}, residual {el["residual"]:.2e}, efficiency '
                f'{el["efficiency_max_relative_error"]:.2e}; gates {att["gates"]}')
            fill('aasc_t5b_phi', '0.600')
            t = text()
            say(f'C4 after phi changed: HISTORICAL = '
                f'{"Comprehensive attribution status: HISTORICAL" in t}; names the counterfactual'
                f' specification = {"counterfactual specification" in t}; '
                f'exceptions {exceptions()}')
            scroll_to('Comprehensive attribution status')
            shot('c_historical_after_phi_change')
            b.close()
    finally:
        proc.terminate()
        proc.wait(timeout=30)


if __name__ == '__main__':
    main(*sys.argv[1:])
