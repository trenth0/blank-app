"""Browser verification of the CV11 corrections (WS-CV-R01..R04) in the real Streamlit interface.

Optional (needs playwright and a Chrome). Steps, each logged with what was actually observed:
 1 load the synthetic Covenant Comparison example      6 change attribution groups; old one invalid
 2 confirm both packages                               7 verify exports
 3 run the Quick analysis                              8 withdraw confirmation; no stale download
 4 inspect results                                     9 reconfirm and rerun (numerical caches)
 5 calculate actual A-to-B attribution                 10 save analysis, open it, rerun, reproduce

Usage: python examples/covenant_workspace_browser_corrections.py [outdir] [chrome-path]
"""
import os
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.join(os.path.dirname(__file__), '..')
sys.path.insert(0, ROOT)


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def main(outdir='/tmp/ws_corr', chrome='/usr/bin/google-chrome'):
    from playwright.sync_api import sync_playwright
    from workspace import cov_compare as CC
    from workspace.state import WorkspaceSession
    os.makedirs(outdir, exist_ok=True)
    ref = WorkspaceSession()
    ref.load_covenant_example()
    changes, _ = CC.candidate_changes(ref.cov.document('A'), ref.cov.document('B'))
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
        else:
            raise RuntimeError('Streamlit did not become healthy')
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=chrome, headless=True)
            ctx = b.new_context(viewport=dict(width=1400, height=950), accept_downloads=True)
            pg = ctx.new_page()

            def exceptions():
                return pg.locator('[data-testid="stException"]').count()

            def goto(name, wait=2500):
                pg.get_by_text(name).first.click()
                pg.wait_for_timeout(wait)

            def shot(name):
                pg.screenshot(path=f'{outdir}/{name}.png', full_page=True)

            def downloads():
                return pg.locator('[data-testid="stDownloadButton"]').count()

            pg.goto(f'http://127.0.0.1:{port}', wait_until='networkidle')
            pg.get_by_text('Credit Structuring Workspace').first.wait_for(timeout=30000)
            pg.get_by_role('button', name='Load Covenant Comparison example').click()
            pg.get_by_text('Covenants (observational)').first.wait_for(timeout=30000)
            pg.wait_for_timeout(1500)
            say(f'1 example loaded; exception banners {exceptions()}')
            pg.get_by_label('Your name (recorded with every confirmation)').fill('browser analyst')
            pg.keyboard.press('Enter')
            pg.wait_for_timeout(1000)
            pg.get_by_role('button', name='Confirm package').first.click()
            pg.wait_for_timeout(1500)
            pg.get_by_role('tab', name='Package B').click()
            pg.get_by_role('button', name='Confirm package').first.click()
            pg.wait_for_timeout(1500)
            pg.get_by_role('tab', name='Package A').click()
            say('2 both packages confirmed: Withdraw buttons visible '
                f'{pg.get_by_role("button", name="Withdraw confirmation").count()}')
            goto('5. Simulation and run')
            for label in ('Confirm this forecast for both deals', 'Accept derived timing',
                          'Accept timing'):
                for btn in pg.get_by_role('button', name=label).all():
                    btn.click()
                    pg.wait_for_timeout(1000)
            t0 = time.time()
            pg.get_by_role('button', name='Run Analysis').click()
            pg.get_by_text('Covenant stage', exact=False).first.wait_for(timeout=300000)
            pg.wait_for_timeout(1500)
            shot('03_run')
            say(f'3 Quick analysis completed in the browser in {time.time() - t0:.0f} s; '
                f'exception banners {exceptions()}')
            goto('6. Risk comparison', 4000)
            shot('04_results')
            text = pg.inner_text('body')
            say('4 results: covenant risk section present = '
                f'{"Covenant risk" in text}; STALE shown = {"STALE" in text}; '
                f'exception banners {exceptions()}')
            # ---- 5/6 attribution
            goto('7. Attribution', 4000)
            shot('05_attribution_page')
            groups = {}
            for c in changes:
                groups[c['id']] = c['covenant_id']
            names = sorted(set(groups.values()))
            say(f'5 attribution: {len(changes)} typed changes in {len(names)} covenants '
                f'{names}; grid editing is attempted through the canvas')
            ok = True
            try:
                grid = pg.get_by_text('Detected typed changes').locator(
                    'xpath=following::*[@data-testid="stDataFrame"][1]')
                grid.scroll_into_view_if_needed()
                pg.wait_for_timeout(800)
                box = grid.bounding_box()
                say(f'  attribution editor grid box {box}')
                # the group column is the last of five; select its first cell, then type a
                # group name and press Enter per row (Enter commits and moves down a row)
                gx = box['x'] + box['width'] - 60
                pg.mouse.click(gx, box['y'] + 35 + 17)
                for i, c in enumerate(changes):
                    pg.keyboard.press('Enter')                 # open the cell editor
                    pg.wait_for_timeout(250)
                    pg.keyboard.press('Control+A')
                    pg.keyboard.type(groups[c['id']], delay=20)
                    pg.keyboard.press('Enter')                 # commit; selection moves down
                    pg.wait_for_timeout(500)
                pg.wait_for_timeout(2500)
            except Exception as e:                                   # noqa: BLE001
                ok = False
                say(f'  grid editing failed: {type(e).__name__}: {e}')
            shot('05b_attribution_grouped')
            for n in names:
                box_ = pg.get_by_label(f'Rationale for grouping into "{n}"')
                if box_.count():
                    box_.fill('all supported changes of this covenant')
                    pg.keyboard.press('Enter')
                    pg.wait_for_timeout(800)
            btn = pg.get_by_role('button', name='Calculate covenant attribution', exact=False)
            enabled = btn.count() and btn.first.is_enabled()
            say(f'  grid editing completed={ok}; attribution button enabled={bool(enabled)}')
            shot('05c_attribution_ready')
            attributed = False
            if enabled:
                t1 = time.time()
                btn.first.click()
                try:
                    pg.get_by_text('Attribution complete', exact=False).first.wait_for(
                        timeout=400000)
                    attributed = True
                    say(f'5 actual A-to-B attribution calculated in {time.time() - t1:.0f} s')
                except Exception:                                      # noqa: BLE001
                    say('5 attribution did not complete in the allotted time')
                shot('05d_attribution_done')
            if attributed and names:
                n0 = names[0]
                rb = pg.get_by_label(f'Rationale for grouping into "{n0}"')
                if rb.count():
                    rb.fill('edited rationale')
                    pg.keyboard.press('Enter')
                    pg.wait_for_timeout(3000)
                    t = pg.inner_text('body')
                    say('6 rationale edited: "previous attribution no longer applies" = '
                        f'{"no longer applies" in t}; "Attribution complete" still shown = '
                        f'{"Attribution complete" in t}; financial/covenant results still '
                        f'current (no STALE banner) = {"STALE" not in t}')
                    shot('06_attribution_invalidated')
            # ---- 7 exports
            goto('9. Report and save', 3000)
            say(f'7 before verification: download buttons {downloads()}')
            vb = pg.get_by_role('button', name='Verify covenant results')
            if vb.count():
                vb.first.click()
                pg.wait_for_timeout(15000)
            pg.get_by_text('Covenant results (observational)').first.scroll_into_view_if_needed()
            shot('07_exports')
            n_ver = downloads()
            say(f'7 after verification: download buttons {n_ver}; exception banners {exceptions()}')
            # ---- 8 withdraw
            goto('4. Covenants', 3000)
            pg.get_by_role('button', name='Withdraw confirmation').first.click()
            pg.wait_for_timeout(2500)
            goto('9. Report and save', 3000)
            t = pg.inner_text('body')
            n_after = downloads()
            say(f'8 confirmation withdrawn: STALE shown = {"STALE" in t}; download buttons '
                f'{n_after} (was {n_ver}); covenant bundle offered = '
                f'{"Download covenant bundle" in t}')
            shot('08_withdrawn_exports')
            # ---- 9 reconfirm, rerun
            goto('4. Covenants', 3000)
            pg.get_by_role('button', name='Confirm package').first.click()
            pg.wait_for_timeout(2500)
            goto('5. Simulation and run', 3000)
            t2 = time.time()
            pg.get_by_role('button', name='Run Analysis').click()
            pg.wait_for_timeout(2000)
            pg.get_by_text('Covenant stage', exact=False).first.wait_for(timeout=300000)
            pg.wait_for_timeout(1500)
            say(f'9 reconfirmed and re-run in {time.time() - t2:.0f} s (numerical caches reused: a '
                'cold run takes the time shown in step 3); exception banners '
                f'{exceptions()}')
            shot('09_rerun')
            # ---- 10 save and restore
            goto('9. Report and save', 3000)
            with pg.expect_download() as d:
                pg.get_by_role('button', name='Save Analysis').click()
            saved = f'{outdir}/saved_analysis.json'
            d.value.save_as(saved)
            say(f'10 analysis saved ({os.path.getsize(saved):,} bytes)')
            pg.goto(f'http://127.0.0.1:{port}', wait_until='networkidle')
            pg.get_by_text('Credit Structuring Workspace').first.wait_for(timeout=30000)
            pg.get_by_role('button', name='Open Saved Analysis').first.click()
            pg.wait_for_timeout(1500)
            pg.locator('input[type="file"]').first.set_input_files(saved)
            pg.wait_for_timeout(1500)
            pg.get_by_role('button', name='Open Saved Analysis').last.click()
            pg.wait_for_timeout(4000)
            t = pg.inner_text('body')
            say('10 restored: "Analysis restored" = '
                f'{"Analysis restored" in t}; "NOT independently authenticated" shown = '
                f'{"NOT independently authenticated" in t}; exception banners {exceptions()}')
            shot('10_restored')
            goto('5. Simulation and run', 3000)
            for label in ('Confirm this forecast for both deals', 'Accept derived timing',
                          'Accept timing'):
                for btn in pg.get_by_role('button', name=label).all():
                    btn.click()
                    pg.wait_for_timeout(1000)
            t3 = time.time()
            pg.get_by_role('button', name='Run Analysis').click()
            pg.get_by_text('Covenant stage', exact=False).first.wait_for(timeout=300000)
            pg.wait_for_timeout(1500)
            goto('9. Report and save', 4000)
            vb = pg.get_by_role('button', name='Verify covenant results')
            if vb.count():
                vb.first.click()
                pg.wait_for_timeout(15000)
            t = pg.inner_text('body')
            say(f'10 restored analysis re-run in {time.time() - t3:.0f} s; reproduction message '
                f'shown = {"Reproduction of the restored file" in t}; '
                f'reproduced = {"every recorded identity equals its re-derivation" in t}; '
                f'exception banners {exceptions()}')
            shot('10b_reproduction')
            b.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    return log


if __name__ == '__main__':
    main(*(sys.argv[1:3]))
