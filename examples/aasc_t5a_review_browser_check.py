"""Real-browser check of the AASC Tranche V-A review corrections (R01-R05), synthetic data only.

Streamlit + Chrome. Steps:
- R01: evaluate B (unitranche) and save it; evaluate A (shipped financing) and attribute a
  term edit (CURRENT); show saved B: A's attribution is not displayed; change the discount rate:
  the attribution is HISTORICAL under its original basis.
- R04: re-evaluate (CURRENT), run a 50-path legacy comparison (CURRENT, basis shown); change the
  legacy seed: HISTORICAL with the actual basis.
- R02 / multi-record: save the current A as a second evaluation; download the package; restore
  it through the uploader (each evaluation replayed and its run regenerated); both evaluations
  HISTORICAL; the restored copy of A (same id as the warm-cached live A) shows authority
  HISTORICAL.
- R03: generate a 2,000-path run, evaluate, try to save: refused (aggregate above the 20 MiB
  upload limit) with sizes; remove the two saved evaluations, save the 2,000-path evaluation,
  download the package (largest representative size), restore it through the uploader.
- R05: lender-economics section shows NPV at each hurdle and the loss distribution over ALL paths.

Usage: python examples/aasc_t5a_review_browser_check.py [outdir] [chrome-path]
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
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def main(outdir='/tmp/aasc_t5a_review_browser', chrome='/usr/bin/google-chrome'):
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
                if k.startswith(('aasc_t5_', 'aasc_t4_')):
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

            pg.goto(f'http://127.0.0.1:{port}', wait_until='networkidle')
            pg.get_by_text('Credit Structuring Workspace').first.wait_for(timeout=30000)
            pg.get_by_label('Your name (recorded with every confirmation)').fill('browser analyst')
            pg.keyboard.press('Enter')
            idle()
            click('sidebar_aasc')
            click('aasc_example_0')
            restore(pkg_in)
            run(500)
            evaluate('Synthetic unitranche')
            tab('Underwriting dashboard (opt-in)')
            click('aasc_t5_save')
            evaluate('Shipped synthetic financing')
            tab('Underwriting dashboard (opt-in)')
            pick('aasc_t5_edit_facility', 'first_lien_tl')
            pick('aasc_t5_edit_field', 'interest/cash_spread')
            fill('aasc_t5_edit_value', '0.0600')
            click('aasc_t5_edit_add')
            click('aasc_t5_attribute')
            t = text()
            say(f'R01a attribution of the latest evaluation A: CURRENT = '
                f'{"Attribution status: CURRENT" in t}; reconciliation passed = '
                f'{"Reconciliation passed" in t}; exceptions {exceptions()}')
            pick('aasc_t5_view', 'saved')
            t = text()
            say(f'R01b saved evaluation B shown: A\'s waterfall hidden = '
                f'{"Reconciliation passed" not in t}; explained = '
                f'{"belongs to evaluation" in t}; exceptions {exceptions()}')
            scroll_to('6. Financing attribution')
            shot('R01b_other_record_hides_attribution')
            pick('aasc_t5_view', 'latest')
            tab('Contractual evaluation (opt-in)')
            fill('aasc_t4_d', '0.1100')
            tab('Underwriting dashboard (opt-in)')
            t = text()
            say(f'R01c discount rate changed: attribution HISTORICAL = '
                f'{"Attribution status: HISTORICAL" in t}; still under its basis = '
                f'{"Reconciliation passed" in t}; exceptions {exceptions()}')
            scroll_to('Attribution status')
            shot('R01c_attribution_historical')
            evaluate()
            tab('Underwriting dashboard (opt-in)')
            fill('aasc_t5_legacy_n', '50')
            click('aasc_t5_legacy')
            t = text()
            say(f'R04a legacy comparison CURRENT = {"Legacy comparison status: CURRENT" in t}; '
                f'basis shown = {"legacy seed 20261212, 50 legacy paths" in t}')
            fill('aasc_t5_legacy_seed', '7')
            t = text()
            say(f'R04b legacy seed changed: HISTORICAL = '
                f'{"Legacy comparison status: HISTORICAL" in t}; actual basis kept = '
                f'{"legacy seed 20261212" in t}; exceptions {exceptions()}')
            scroll_to('Legacy comparison status')
            shot('R04b_legacy_historical')
            scroll_to('NPV at each hurdle')
            t = text()
            say(f'R05 NPV at each hurdle shown = {"NPV at each hurdle" in t}; loss distribution '
                f'over ALL paths = {"Loss per path over ALL" in t}')
            shot('R05_npv_hurdle')
            scroll_to('Loss per path over ALL')
            shot('R05_loss_distribution')
            path_text = text()
            live_a = 'authority LIVE' in path_text
            click('aasc_t5_save')
            t = text()
            say(f'R02a second evaluation saved = {"Saved. The workspace package" in t}; latest '
                f'path view authority LIVE before restore (warm cache) = {live_a}')
            pkg2 = download('package_two_evaluations.json')
            d2 = json.load(open(pkg2))
            say(f'R02b package: format {d2["format"]}, {len(d2["contractual_evaluations"])} saved '
                f'evaluations, {os.path.getsize(pkg2) / 2 ** 20:.2f} MiB')
            secs = restore(pkg2)
            t = text()
            say(f'R02c restored through the uploader with replay and run regeneration in '
                f'{secs:.1f} s; note = {"2 saved contractual evaluation(s) restored" in t}; '
                f'exceptions {exceptions()}')
            tab('Underwriting dashboard (opt-in)')
            a_id = d2['contractual_evaluations'][1]['evaluation_id']
            pick('aasc_t5_view', a_id[:12])
            t = text()
            say(f'R01d restored copy of A (same id as the cached live A): authority HISTORICAL = '
                f'{"authority HISTORICAL" in t and "authority LIVE" not in t}; status HISTORICAL '
                f'= {"HISTORICAL: restored record" in t}')
            scroll_to('2. Path inspection')
            shot('R01d_restored_copy_historical')
            run(2000)
            evaluate('Shipped synthetic financing')
            tab('Underwriting dashboard (opt-in)')
            pick('aasc_t5_view', 'latest')
            click('aasc_t5_save')
            t = text()
            say(f'R03a 2,000-path evaluation with 2 saved: save refused (aggregate above the '
                f'upload limit) = {"not saved: the workspace package would be" in t and "aggregate" in t}'
                f'; sizes and alternatives shown = {"fewer paths" in t}')
            scroll_to('not saved')
            shot('R03a_save_refused')
            for _ in range(2):                   # remove both saved evaluations
                idle()
                key('aasc_t5_rm').locator('input').first.click()
                pg.wait_for_timeout(400)
                pg.keyboard.press('ArrowDown')
                pg.keyboard.press('Enter')
                idle()
                click('aasc_t5_rm_go')
            t0 = time.time()
            click('aasc_t5_save')
            t = text()
            say(f'R03b after removing both: 2,000-path evaluation saved = '
                f'{"Saved. The workspace package" in t} ({time.time() - t0:.1f} s)')
            big = download('package_2000_paths.json')
            db = json.load(open(big))
            size = os.path.getsize(big)
            say(f'R03c largest representative package: {size / 2 ** 20:.2f} MiB ({size:,} bytes) '
                f'<= 20 MiB = {size <= 20 * 2 ** 20}; evaluations '
                f'{len(db["contractual_evaluations"])}, paths '
                f'{db["contractual_evaluations"][0]["manifest"]["source_run"]["n_paths"]}')
            secs = restore(big)
            t = text()
            say(f'R03d restored through the uploader in {secs:.1f} s = '
                f'{"1 saved contractual evaluation(s) restored" in t}; exceptions {exceptions()}')
            tab('Underwriting dashboard (opt-in)')
            pick('aasc_t5_view', 'saved')
            t = text()
            say(f'R03e restored 2,000-path evaluation HISTORICAL = '
                f'{"HISTORICAL: restored record" in t}; exceptions {exceptions()}')
            shot('R03e_restored_largest')
            b.close()
    finally:
        proc.terminate()
        proc.wait(timeout=20)
    return log


if __name__ == '__main__':
    main(*sys.argv[1:])
