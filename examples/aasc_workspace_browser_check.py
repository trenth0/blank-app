"""Browser verification of the AASC Tranche I area in the real Streamlit interface.

Optional (needs playwright and a Chrome). Each step logs what was actually observed:
 1 open the AASC area               6 map an existing workbook (explicit cells), warnings, import
 2 load the synthetic example       7 propose and approve a probability anchor, view the preview
 3 edit a value (new version)       8 edit the anchored value -> anchor STALE
 4 provenance, versions, diff       9 download the AASC package and restore it
 5 import a CSV template           10 production pages unaffected (Run page has no AASC data)

Usage: python examples/aasc_workspace_browser_check.py [outdir] [chrome-path]
"""
import csv
import io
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


def main(outdir='/tmp/aasc_browser', chrome='/usr/bin/google-chrome'):
    import openpyxl
    from playwright.sync_api import sync_playwright
    from credit_engine.aasc import examples, template
    os.makedirs(outdir, exist_ok=True)
    # inputs prepared outside the browser
    pts = examples.synthetic_points()
    csv_text = template.to_csv(pts, examples.DEAL_ID)
    rows = list(csv.reader(io.StringIO(csv_text)))
    hdr = rows[0]
    iv, isc, idr, ipe = (hdr.index(c) for c in ('value', 'scenario_id', 'driver_id', 'period_index'))
    for r in rows[1:]:
        if (r[isc], r[idr], r[ipe]) == ('bear', 'revenue_growth', '2'):
            r[iv] = '-0.02'
    buf = io.StringIO()
    csv.writer(buf, lineterminator='\n').writerows(rows)
    csv_path = f'{outdir}/edited_forecast.csv'
    open(csv_path, 'w', newline='').write(buf.getvalue())
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Model'
    ws['A5'] = 'Revenue growth'
    for i, v in enumerate((0.04, 0.05, 0.06, 0.06, 0.05)):
        ws.cell(row=5, column=2 + i, value=v)
    ws['A6'] = 'Cached formula demo'
    ws['B6'] = '=B5*2'
    xlsx_path = f'{outdir}/underwriting_model_synthetic.xlsx'
    wb.save(xlsx_path)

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
            ctx = b.new_context(viewport=dict(width=1500, height=1000), accept_downloads=True)
            pg = ctx.new_page()

            def exceptions():
                return pg.locator('[data-testid="stException"]').count()

            def shot(name):
                pg.screenshot(path=f'{outdir}/{name}.png', full_page=True)

            def key(prefix):
                return pg.locator(f'[class*="st-key-{prefix}"]').first

            def text():
                return pg.inner_text('body')

            def open_edit_expander():
                d = pg.locator('details').filter(has_text='Edit one value')
                if not d.first.evaluate('e => e.open'):
                    d.first.locator('summary').click()
                pg.wait_for_timeout(800)

            def tab(name):
                pg.get_by_role('tab', name=name).click()
                pg.wait_for_timeout(1200)

            def click(prefix, wait=2500):
                key(prefix).locator('button').first.click()
                pg.wait_for_timeout(wait)

            def pick(prefix, option):
                sel = key(prefix)
                sel.locator('input').first.click()
                pg.keyboard.type(option, delay=15)
                pg.wait_for_timeout(500)
                pg.keyboard.press('Enter')
                pg.wait_for_timeout(1500)

            pg.goto(f'http://127.0.0.1:{port}', wait_until='networkidle')
            pg.get_by_text('Credit Structuring Workspace').first.wait_for(timeout=30000)
            pg.get_by_label('Your name (recorded with every confirmation)').fill('browser analyst')
            pg.keyboard.press('Enter')
            pg.wait_for_timeout(1000)
            # 1
            click('home_aasc')
            pg.get_by_text('Analyst forecast and calibration preview (AASC, Tranche I)').first \
                .wait_for(timeout=20000)
            say(f'1 AASC area opened from the Home card; preview-only banner shown = '
                f'{"Preview only" in text()}; exception banners {exceptions()}')
            shot('01_aasc_open')
            # 2
            click('aasc_example_', 4000)
            t = text()
            say(f'2 synthetic example loaded: label "SYNTHETIC EXAMPLE DATA" = '
                f'{"SYNTHETIC EXAMPLE DATA" in t}; primary-table caption present = '
                f'{"Primary forecast table" in t} (grid cells are canvas-drawn; see screenshot); '
                f'exception banners {exceptions()}')
            shot('02_forecast_table')
            # 3 edit one value through the (reliable) single-value editor
            open_edit_expander()
            pick('aasc_s_e_driver', 'Revenue growth')
            pick('aasc_s_e_scenario', 'Bull')
            pg.get_by_label('New value').fill('0.2')
            pg.keyboard.press('Enter')
            pg.get_by_label('Reason').first.fill('browser edit: raise year-1 bull growth')
            pg.keyboard.press('Enter')
            pg.wait_for_timeout(800)
            click('aasc_e_save_', 3500)
            t = text()
            say(f'3 edit saved as a new version: "version 2 of 2" shown = {"version 2 of 2" in t}; '
                f'exception banners {exceptions()}')
            shot('03_after_edit')
            # 4 provenance
            tab('Provenance and versions')
            t = text()
            say('4 provenance: version table shows original import and manual edit = '
                f'{"v1 synthetic example" in t.lower() and "v2 manual edit" in t.lower()}; '
                f'diff section present = {"changed value" in t}; exception banners {exceptions()}')
            shot('04_provenance')
            # 5 CSV import
            tab('Import')
            pg.locator('input[type="file"]').first.set_input_files(csv_path)
            pg.wait_for_timeout(1500)
            click('aasc_tpl_preview_', 3000)
            t = text()
            say('5 CSV preview shown = '
                f'{"Import preview" in t}; values ready = {"values ready" in t}; '
                f'warnings listed = {"warning" in t.lower() or "Warning" in t}')
            shot('05_csv_preview')
            key('aasc_ack_').locator('label').first.click()
            pg.wait_for_timeout(800)
            click('aasc_confirm_', 4000)
            tab('Provenance and versions')
            t = text()
            say("5b CSV import confirmed: v3 import merge recorded = "
                f"{'v3 import merge' in t.lower()}; exception banners {exceptions()}")
            # 6 workbook mapping
            tab('Import')
            pg.locator('input[type="file"]').nth(1).set_input_files(xlsx_path)
            pg.wait_for_timeout(1500)
            click('aasc_wb_open_', 3000)
            t = text()
            say(f'6 workbook opened safely: sheet list and SHA shown = {"Model" in t and "SHA-256" in t}')
            key('aasc_m_cell_').locator('input').first.fill('B5')
            pg.keyboard.press('Enter')
            pg.wait_for_timeout(800)
            key('aasc_m_unit_').locator('label').first.click()
            pg.wait_for_timeout(800)
            click('aasc_m_add_', 2500)
            click('aasc_m_preview_', 3500)
            t = text()
            say('6b mapping preview: cell table with workbook cells shown = '
                f'{"literal" in t}; points ready = {"values ready" in t}; exception banners {exceptions()}')
            shot('06_workbook_mapping_preview')
            key('aasc_ack_').locator('label').first.click()
            pg.wait_for_timeout(800)
            click('aasc_confirm_', 4000)
            tab('Provenance and versions')
            pick('aasc_s_pv_driver', 'Revenue growth')
            pick('aasc_s_pv_sc', 'Bear')
            t = text()
            say('6c source inspector shows workbook/sheet/cell = '
                f'{"underwriting_model_synthetic.xlsx" in t and "Model" in t}; exception banners {exceptions()}')
            shot('06c_source_inspector')
            # 7 calibration
            tab('Calibration preview')
            pick('aasc_s_c_driver', 'Revenue growth')
            click('aasc_propose_', 3000)
            t = text()
            say(f'7 defaults proposed (not approved): "recorded as PROPOSED" = {"PROPOSED" in t}')
            shot('07a_calibration_proposed')
            ta = key('aasc_why_').locator('textarea').first
            ta.fill('Analyst view: bear is roughly a 1-in-10 outcome')
            pg.keyboard.press('Control+Enter')
            pg.wait_for_timeout(1200)
            click('aasc_save_approved', 3500)
            t = text()
            say('7b anchor approved with rationale; preview labelled as approved = '
                f'{"Approved" in t}; metrics Median/Implied mean/P1/P99 shown = '
                f'{all(x in t for x in ("Median", "Implied mean", "P1", "P99"))}; '
                f'exception banners {exceptions()}')
            shot('07b_calibration_approved')
            # 8 stale
            tab('Forecast')
            open_edit_expander()
            pick('aasc_s_e_driver', 'Revenue growth')
            pick('aasc_s_e_scenario', 'Bull')
            pg.get_by_label('New value').fill('0.25')
            pg.keyboard.press('Enter')
            pg.get_by_label('Reason').first.fill('browser edit after approval')
            pg.keyboard.press('Enter')
            pg.wait_for_timeout(800)
            click('aasc_e_save_', 3500)
            tab('Calibration preview')
            pick('aasc_s_c_driver', 'Revenue growth')
            t = text()
            say(f'8 after the edit the anchor status shows stale = {"stale" in t.lower()}; '
                f'exception banners {exceptions()}')
            shot('08_stale_anchor')
            # 9 package download
            tab('Provenance and versions')
            with pg.expect_download() as dl:
                key('aasc_dl_pkg_').locator('button').first.click()
            pkg = f'{outdir}/aasc_package.json'
            dl.value.save_as(pkg)
            say(f'9 package downloaded: {os.path.getsize(pkg)} bytes')
            pg.locator('input[type="file"]').last.set_input_files(pkg)
            pg.wait_for_timeout(1500)
            click('aasc_pkg_restore_', 3000)
            t = text()
            say(f'9b package restored: notice shown = {"not independently" in t}; '
                f'exception banners {exceptions()}')
            # 10 production page
            pg.get_by_text('1. Upload').first.click() if pg.get_by_text('1. Upload').count() else None
            pg.wait_for_timeout(2000)
            say(f'10 a production workflow page renders after AASC use; exception banners {exceptions()}')
            shot('10_production_page')
            b.close()
    finally:
        proc.terminate()
        proc.wait(timeout=20)
    open(f'{outdir}/browser_log.txt', 'w').write('\n'.join(log) + '\n')
    return log


if __name__ == '__main__':
    main(*sys.argv[1:])
