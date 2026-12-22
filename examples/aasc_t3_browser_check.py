"""Browser verification of the AASC Tranche III joint dependence preview (real Streamlit + Chrome).

Steps: restore a SYNTHETIC package (example forecast, explicit synthetic marginal approvals and a
PROPOSED dependence specification); open the Joint dependence preview tab; select drivers (one
approved deterministic driver becomes fixed); inspect exclusions; build the working copy (it takes
the proposed values); try to edit a pair in the grid; set phi to blank (approval blocked: no
default), restore it, approve the displayed specification; an unsaved phi change shows UNSAVED;
generate an approved run with the independence comparison; inspect marginal reconciliation,
realised dependence, scatter, trajectories, joint events, persistence and path inspection; make a
selected marginal stale through a forecast edit and see the approved run refused; download the
format-4 package; a production page still renders.

Usage: python examples/aasc_t3_browser_check.py [outdir] [chrome-path]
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
    w.record_dependence(s, 'browser analyst', '', 'proposed', J.spec_fingerprint(s))
    json.dump(w.to_document(), open(path, 'w'))


def main(outdir='/tmp/aasc_t3_browser', chrome='/usr/bin/google-chrome'):
    from playwright.sync_api import sync_playwright
    os.makedirs(outdir, exist_ok=True)
    pkg_in = f'{outdir}/aasc_t3_synthetic_input.json'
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
            pg.locator('input[type="file"]').last.set_input_files(pkg_in)
            idle()
            click('aasc_pkg_restore_')
            restored = 'Restored: the file is self-consistent' in text()
            shot('B1_restored')
            say(f'B1 restore notice shown = {restored}; synthetic package restored (explicit synthetic approvals, PROPOSED dependence '
                f'specification); exception banners {exceptions()}')
            tab('Joint dependence preview')
            shot('B1b_dependence_tab')
            for name in ('Revenue growth', 'EBITDA margin', 'Reference rate', 'Cash tax rate'):
                pick('aasc_dep_s_drivers', name)
            t = text()
            say(f'B2 the four drivers are offered and selected: '
                f'{all(n in t for n in ("Revenue growth", "EBITDA margin", "Cash tax rate"))}; '
                f'exclusions expander listed = {"Excluded or ineligible drivers" in t}')
            pg.locator('details').filter(has_text='Excluded or ineligible drivers').first.locator(
                'summary').click()
            idle()
            shot('B2_selection_and_exclusions')
            click('aasc_dep_build_')
            t = text()
            say('B3 working copy built from the PROPOSED values; cash_tax_rate fixed (no '
                'stochastic dimension) = '
                f'{"Fixed (approved deterministic, no stochastic dimension): cash_tax_rate" in t}'
                f'; heatmap shown = '
                f'{pg.locator(chr(91) + "data-testid=stVegaLiteChart" + chr(93)).count() >= 1}')
            show_last_chart()
            shot('B3_working_copy_heatmap')
            # grid editing: try to type into the first latent-correlation cell
            edited = False
            try:
                grid = key('aasc_dep_pairs_').locator('canvas').first
                box = grid.bounding_box()
                pg.mouse.dblclick(box['x'] + 330, box['y'] + 52)
                pg.wait_for_timeout(600)
                pg.keyboard.press('Control+a')
                pg.keyboard.type('0.55', delay=30)
                pg.keyboard.press('Enter')
                idle()
                edited = 'UNSAVED' in text()
            except Exception as e:                               # noqa: BLE001
                say(f'B4 grid edit raised {type(e).__name__}')
            say(f'B4 direct grid-canvas edit of a pair value produced an UNSAVED banner = '
                f'{edited} (if False: canvas editing is not automated; the same control logic is '
                'covered by the AppTest session-state injection tests)')
            if edited:
                shot('B4_grid_edit_unsaved')
                click('aasc_dep_build_')               # rebuild: back to the recorded values
            fill('aasc_dep_phi_', '')
            t = text()
            say('B5 phi blank -> "has not been set" shown = '
                f'{"has not been set" in t}; approve disabled = '
                f'{disabled("aasc_dep_dep_approved_")}')
            shot('B5_phi_not_set')
            fill('aasc_dep_phi_', '0.5')
            fill('aasc_dep_dep_rat_', 'synthetic browser approval')
            click('aasc_dep_dep_approved_')
            t = text()
            say(f'B6 approved: status APPROVED = {"Current dependence status: **APPROVED**" in t or "Current dependence status: APPROVED" in t}; '
                f'"IS the recorded APPROVED one" = {"IS the recorded APPROVED one" in t}')
            shot('B6_approved')
            fill('aasc_dep_phi_', '0.7')
            t = text()
            say(f'B7 unsaved phi 0.7 -> UNSAVED banner = '
                f'{"UNSAVED: the displayed specification differs" in t}')
            shot('B7_unsaved_phi')
            click('aasc_dep_gen_')
            t = text()
            ok_gen = 'Results: APPROVED run' in t and '(CURRENT)' in t
            say(f'B8 approved run generated with the independence comparison = {ok_gen}; the run '
                f'used phi 0.5 (approved), not the unsaved 0.7 = {"phi 0.5" in t}; exception '
                f'banners {exceptions()}')
            shot('B8_run_marginals')
            tab('Dependence')
            t = headers()
            say(f'B9 dependence diagnostics: input / realised latent / Spearman reference / '
                f'Pearson of values columns shown = '
                f'{all(s in t for s in ("Input_latent", "Realised_latent", "Spearman_reference", "Realised_Pearson_values"))}'
                f'; scatter chart = {pg.locator(chr(91) + "data-testid=stVegaLiteChart" + chr(93)).count() >= 2}')
            show_last_chart()
            shot('B9_dependence_scatter')
            tab('Trajectories')
            show_last_chart()
            shot('B10_trajectories')
            say(f'B10 trajectories chart rendered; exception banners {exceptions()}')
            tab('Joint events')
            t = text() + ' ' + headers()
            say('B11 joint event: inequalities, Wilson interval, exact independence and copula '
                'references, the paired comparison and its matching columns shown = '
                f'{all(s in t for s in ("X <= -0.05", "Wilson_95", "Independence_exact", "Copula_reference", "Paired_difference", "Matched", "Pairing"))}')
            show_last_table()
            shot('B11_joint_events')
            tab('Persistence')
            shot('B12_persistence')
            tab('Path inspection')
            t = headers()
            say(f'B12 persistence and path inspection rendered; path table has latent and value '
                f'columns = {"latent" in t and "value" in t}; exception banners {exceptions()}')
            shot('B12b_path_inspection')
            # make a selected marginal stale through a forecast edit (Forecast tab, one value)
            tab('Forecast')
            pg.locator('details').filter(has_text='Edit one value').first.locator(
                'summary').click()
            idle()
            pick('aasc_s_e_driver', 'EBITDA margin')
            pick('aasc_s_e_period', 'Y2')
            pick('aasc_s_e_scenario', 'Bear')
            fill('aasc_e_value_', '0.18')
            fill('aasc_e_reason_', 'browser check: bear margin revised')
            click('aasc_e_save_')
            tab('Joint dependence preview')
            t = text()
            stale = 'STALE' in t and 'ebitda_margin, period 2' in t
            click('aasc_dep_gen_')
            t2 = text()
            say(f'B13 forecast edit of a selected marginal -> dependence STALE with the reason = '
                f'{stale}; approved run refused = '
                f'{"no current approved dependence specification" in t2}; the earlier results '
                f'stay visible as HISTORICAL, not executable = '
                f'{"(HISTORICAL)" in t2 and "HISTORICAL / STALE RUN" in t2}')
            shot('B13_stale')
            tab('Provenance and versions')
            with pg.expect_download() as dl:
                key('aasc_dl_pkg_').locator('button').first.click()
            out = f'{outdir}/aasc_t3_package.json'
            dl.value.save_as(out)
            doc = json.load(open(out))
            say(f'B14 package downloaded: format 4 = {doc["format"] == "AASC-WORKSPACE-PACKAGE-4"}'
                f'; dependence events {len(doc["dependence"]["events"])}; run records '
                f'{len(doc["joint_runs"])}; paths stored = {"values" in doc["joint_runs"][0]}')
            pg.get_by_text('2. Operating forecast').first.click()
            idle()
            say(f'B15 a production workflow page renders afterwards; exception banners '
                f'{exceptions()}')
            shot('B15_production_page')
            b.close()
    finally:
        proc.terminate()
        proc.wait(timeout=20)
    open(f'{outdir}/browser_log.txt', 'w').write('\n'.join(log) + '\n')
    return log


if __name__ == '__main__':
    main(*sys.argv[1:])
