"""Real-browser check of the AASC Tranche V-B second review corrections AASC-VB-R06..R08 (synthetic
data only; Streamlit + headless Chrome) on the changed input and status surfaces.

Steps:
- R08: matrix JSON with oversized integers (401 digits, positive and negative): typed refusal
  ("outside the float range"), no exception, run button disabled.
- R06: a CURRENT attribution (phi 0.7 plus one section 5 financing edit): the reconciliation line
  states the exact published-number check; the downloaded JSON's residuals equal the exact
  rational residual of the published numbers and pass 1e-9 x max(1, |total change|).
- R07: changing the section 5 edits (a second financing edit) makes the held attribution
  HISTORICAL naming the financing groups (full identity).
- R06 at the UI's most extreme discount rate (-0.9999): CURRENT, reconciled, strict JSON.

Usage: python examples/aasc_t5b_review2_browser_check.py [outdir] [chrome-path]
"""
from fractions import Fraction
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


def main(outdir='/tmp/aasc_t5b_review2_browser', chrome='/usr/bin/google-chrome'):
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

            def exact_residual(r):
                t = Fraction(r['reference_value']) - Fraction(r['target_value']) + sum(
                    Fraction(x) for x in r['contributions'].values())
                return float(t)

            def check_json(att, tag):
                out = []
                for m, r in att['shapley'].items():
                    if r.get('value', 0) is None:
                        out.append(f'{m}: unavailable ({r["reason"][:60]})')
                        continue
                    ex = exact_residual(r)
                    ok = r['residual'] == ex and abs(ex) <= 1e-9 * max(1.0, abs(r['total_change']))
                    out.append(f'{m}: residual {r["residual"]!r} = exact {ex!r}, passes = {ok}')
                say(f'{tag} JSON: ' + '; '.join(out))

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
            big = '1' + '0' * 400
            for txt in (f'[[1, {big}, 0], [{big}, 1, 0], [0, 0, 1]]',
                        f'[[1, 0, 0], [0, 1, 0], [0, 0, -{big}]]'):
                set_matrix(txt)
                t = text()
                say(f'R08 oversized-integer matrix ({txt[:12]}...): refused = {"refused" in t}, '
                    f'"outside the float range" = {"outside the float range" in t}, run '
                    f'disabled = {run_disabled()}, exceptions {exceptions()}')
            scroll_to('outside the float range')
            shot('r08_oversized_integer_matrix')
            set_matrix('')
            # one financing edit as a player
            pick('aasc_t5_edit_facility', 'first_lien_tl')
            pick('aasc_t5_edit_field', 'interest/cash_spread')
            fill('aasc_t5_edit_value', '0.0600')
            click('aasc_t5_edit_add')
            scroll_to('9. Comprehensive attribution')
            phi_inputs()
            check('aasc_t5b_use_fin')
            click('aasc_t5b_run', 900000)
            t = text()
            say(f'R06 attribution: status {status_line(t)}; "Reconciliation passed" = '
                f'{"Reconciliation passed" in t}; states the exact published-number check = '
                f'{"published numbers, exact" in t}; exceptions {exceptions()}')
            att = download_att('attribution.json')
            say(f'R06 players {[p["id"] for p in att["players"]]}, status {att["status"]}')
            check_json(att, 'R06')
            scroll_to('Reconciliation passed')
            shot('r06_reconciliation_published_numbers')
            # R07: change the financing edits
            fill('aasc_t5_edit_value', '0.0700')
            click('aasc_t5_edit_add')
            t = text()
            say(f'R07 edits changed: status {status_line(t)}; names the financing groups = '
                f'{"financing groups" in t}; exceptions {exceptions()}')
            scroll_to('Comprehensive attribution status')
            shot('r07_historical_after_financing_change')
            # extreme discount
            click('aasc_t5_edit_clear')
            tab('Contractual evaluation (opt-in)')
            fill('aasc_t4_d', '-0.9999')
            click('aasc_t4_go')
            tab('Underwriting dashboard (opt-in)')
            scroll_to('9. Comprehensive attribution')
            phi_inputs()
            click('aasc_t5b_run', 900000)
            t = text()
            att = download_att('extreme_discount_attribution.json')
            say(f'R06 discount -0.9999: status {status_line(t)}; "Reconciliation passed" = '
                f'{"Reconciliation passed" in t}; exceptions {exceptions()}')
            check_json(att, 'R06 discount -0.9999')
            scroll_to('Expected lender NPV (USD m): contribution waterfall')
            shot('r06_extreme_discount_npv')
            b.close()
    finally:
        proc.terminate()
        proc.wait(timeout=30)


if __name__ == '__main__':
    main(*sys.argv[1:])
