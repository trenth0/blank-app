"""Browser verification of the AASC Tranche I area in the real Streamlit interface.

Optional (needs playwright and a Chrome). Each step logs what was actually observed:
 1 open the AASC area               6 map an existing workbook (explicit cells), warnings, import
 2 load the synthetic example       7 propose and approve a probability anchor, view the preview
 3 edit a value (new version)       8 edit the anchored value -> anchor STALE
 4 provenance, versions, diff       9 download the AASC package and restore it
 5 import a CSV template           10 production pages unaffected (Run page has no AASC data)
PR #21 review steps (labelled R01..R04): forecast approval, stale after an edit and after a
same-value re-import from another source, historical version view; every warning listed and
merge described as a new version; mapping change and failed workbook open discard the preview;
an unsaved percentile change shown as UNSAVED DRAFT, never as approved.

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
    warn_pts = [dict(p, value=None, status='missing') for p in pts if p['scenario_id'] == 'base']
    warn_path = f'{outdir}/base_only_missing.csv'
    open(warn_path, 'w', newline='').write(template.to_csv(warn_pts, examples.DEAL_ID))
    bad_path = f'{outdir}/corrupt_workbook.xlsx'
    open(bad_path, 'wb').write(b'this is not a workbook')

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
                return pg.inner_text('body')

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
            # R01a approve the revenue-growth rows of version 1
            pick('aasc_s_driver_filter', 'Revenue growth')
            click('aasc_ap_approved_', 3500)
            t = text()
            say('R01a revenue-growth rows approved at version 1: caption "5 approved" = '
                f'{"5 approved" in t}; exception banners {exceptions()}')
            shot('R01a_approved_v1')
            # R06 edit a grid cell through the canvas, then try to review / approve
            grid = pg.locator('[data-testid="stDataFrame"]').first
            grid.scroll_into_view_if_needed()
            idle()
            box = grid.bounding_box()
            pg.mouse.click(box['x'] + 40, box['y'] + 35 + 17)      # first data cell (Driver, H1)
            pg.wait_for_timeout(300)
            for _ in range(4):
                pg.keyboard.press('ArrowRight')                     # -> Bull column
            for _ in range(2):
                pg.keyboard.press('ArrowDown')                      # -> row Y1
            pg.keyboard.press('Enter')
            pg.wait_for_timeout(300)
            pg.keyboard.press('Control+A')
            pg.keyboard.type('0.55', delay=30)
            pg.keyboard.press('Enter')
            pg.wait_for_timeout(600)
            pg.mouse.click(box['x'] + box['width'] + 20, box['y'] - 30)   # leave the grid
            t = text()
            edited_ok = '1 UNSAVED grid edit' in t
            appr_disabled = key('aasc_ap_approved_').locator('button').first.is_disabled()
            rev_disabled = key('aasc_ap_reviewed_').locator('button').first.is_disabled()
            say(f'R06a canvas edit of bull Y1 to 0.55 registered ("1 UNSAVED grid edit") = '
                f'{edited_ok}; "Approve shown values" disabled = {appr_disabled}; "Mark shown values '
                f'reviewed" disabled = {rev_disabled}; reason shown = '
                f'{"Review and approval disabled" in t}')
            shot('R06a_unsaved_grid_edit_blocks_approval')
            click('aasc_discard_edits_', 2500)
            t = text()
            say('R06b after "Discard unsaved grid edits": no unsaved-edit warning = '
                f'{"UNSAVED grid edit" not in t}; approval enabled again = '
                f'{not key("aasc_ap_approved_").locator("button").first.is_disabled()}')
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
            say('R01b after editing year-1 bull, version 2 shows the edited row stale and the '
                f'others still approved ("1 stale" and "4 approved") = '
                f'{"1 stale" in t and "4 approved" in t}')
            shot('03_after_edit')
            pick('aasc_version_', 'v1 ')
            t = text()
            say('R01c historical version 1 still shows its approvals ("5 approved", read-only) = '
                f'{"5 approved" in t and "read-only" in t}; exception banners {exceptions()}')
            shot('R01c_history_v1')
            pick('aasc_version_', 'v2 ')
            # 4 provenance
            tab('Provenance and versions')
            t = text()
            say('4 provenance: version table shows original import and manual edit = '
                f'{"v1 synthetic example" in t.lower() and "v2 manual edit" in t.lower()}; '
                f'diff section present = {"changed value" in t}; exception banners {exceptions()}')
            shot('04_provenance')
            # 5 CSV import
            tab('Import')
            pg.locator('input[type="file"]').first.set_input_files(warn_path)
            pg.wait_for_timeout(1500)
            click('aasc_tpl_preview_', 3500)
            t = text()
            say('R04a a template with many warnings: every warning listed = '
                f'{"All 124 warnings (every one is listed" in t}; acknowledgement names the count '
                f'and the preview = {"I have read all 124 warning(s) of preview" in t}')
            shot('R04a_all_warnings')
            pg.locator('input[type="file"]').first.set_input_files(csv_path)
            pg.wait_for_timeout(2500)
            t = text()
            say('R04e selecting a different template file discards the old preview (no Confirm '
                f'button; notice shown) = {"Confirm and import" not in t} / '
                f'{"discarded: a different template file was selected" in t}')
            click('aasc_tpl_preview_', 3000)
            t = text()
            say('5 CSV preview shown = '
                f'{"Import preview" in t}; values ready = {"values ready" in t}')
            say('R04f merge option described as a new version = '
                f'{"Merge: a NEW VERSION of the working forecast" in t}; no "immutable original '
                f'version" wording = {"immutable original version" not in t}')
            shot('05_csv_preview')
            ensure_checked('aasc_ack_')
            click('aasc_confirm_', 4000)
            t = text()
            say('R04g confirmation message says merged new version = '
                f'{"a new version merged over the working forecast" in t}')
            tab('Provenance and versions')
            t = text()
            say("5b CSV import confirmed: v3 import merge recorded = "
                f"{'v3 import merge' in t.lower()}; exception banners {exceptions()}")
            tab('Forecast')
            t = text()
            say('R01d the CSV re-import gave every revenue-growth point a new source (mostly the '
                'same numbers): all 7 rows are stale, none approved ("7 stale" at version 3) = '
                f'{"(version 3): 7 stale" in t}')
            shot('R01d_after_reimport')
            # 6 workbook mapping
            tab('Import')
            pg.locator('input[type="file"]').nth(1).set_input_files(bad_path)
            pg.wait_for_timeout(1500)
            click('aasc_wb_open_', 3000)
            t = text()
            say(f'R04b a corrupt workbook is refused and nothing is open (no mapping editor) = '
                f'{"could not" in t or "not an .xlsx" in t} / {"Start cell" not in t}')
            shot('R04b_refused_workbook')
            pg.locator('input[type="file"]').nth(1).set_input_files(xlsx_path)
            pg.wait_for_timeout(1500)
            click('aasc_wb_open_', 3000)
            t = text()
            say(f'6 workbook opened safely: sheet list and SHA shown = {"Model" in t and "SHA-256" in t}')
            key('aasc_m_cell_').locator('input').first.fill('B5')
            pg.keyboard.press('Enter')
            pg.wait_for_timeout(800)
            ensure_checked('aasc_m_unit_')
            click('aasc_m_add_', 2500)
            click('aasc_m_preview_', 3500)
            t = text()
            say('6b mapping preview: cell table with workbook cells shown = '
                f'{"literal" in t}; points ready = {"values ready" in t}; exception banners {exceptions()}')
            shot('06_workbook_mapping_preview')
            pick('aasc_m_sc_', 'Bull')
            ensure_checked('aasc_m_unit_')
            click('aasc_m_add_', 2500)
            t = text()
            say('R04c adding a mapping after the preview discards it (no Confirm button; notice '
                f'shown) = {"Confirm and import" not in t} / {"discarded: the mapping changed" in t}')
            shot('R04c_preview_discarded')
            click('aasc_m_pop_', 2500)
            click('aasc_m_preview_', 3500)
            t = text()
            say(f'R04d preview made again for the one mapping: values ready = {"values ready" in t}; '
                f'preview identifier shown = {"Import preview `" in t or "Import preview" in t}')
            ensure_checked('aasc_ack_')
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
            inp = key('aasc_pct_bear_').locator('input').first
            inp.fill('0.2')
            pg.keyboard.press('Enter')
            pg.wait_for_timeout(2500)
            t = text()
            say('R03a bear percentile changed to 0.2 WITHOUT saving: "UNSAVED DRAFT" shown = '
                f'{"UNSAVED DRAFT" in t}; no "Approved anchors" label = {"Approved anchors" not in t}; '
                f'saved record still approved = {"Saved anchors: approved" in t}')
            shot('R03a_unsaved_draft')
            inp = key('aasc_pct_bear_').locator('input').first
            inp.fill('0.1')
            pg.keyboard.press('Enter')
            pg.wait_for_timeout(2500)
            t = text()
            say('R03b screen equal to the saved record again: approved label back and no draft '
                f'notice = {"Approved anchors" in t} / {"UNSAVED DRAFT" not in t}')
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
            # R08 a FIRST import in a fresh session: deal identifier and file identity binding
            p2 = ctx.new_page()
            pg = p2
            pg.goto(f'http://127.0.0.1:{port}', wait_until='networkidle')
            pg.get_by_text('Credit Structuring Workspace').first.wait_for(timeout=30000)
            pg.get_by_label('Your name (recorded with every confirmation)').fill('browser analyst')
            pg.keyboard.press('Enter')
            idle()
            click('home_aasc')
            tab('Import')
            pg.locator('input[type="file"]').nth(1).set_input_files(xlsx_path)
            idle()
            click('aasc_wb_open_', 3000)
            key('aasc_m_cell_').locator('input').first.fill('B5')
            pg.keyboard.press('Enter')
            ensure_checked('aasc_m_unit_')
            click('aasc_m_add_', 2500)
            key('aasc_m_deal_').locator('input').first.fill('SYNTH-D1')
            pg.keyboard.press('Enter')
            click('aasc_m_preview_', 3500)
            t = text()
            say('R08a first-import preview names the target deal next to the confirmation '
                f'("deal SYNTH-D1") = {"You are confirming preview" in t and "deal SYNTH-D1" in t}')
            shot('R08a_first_import_preview')
            key('aasc_m_deal_').locator('input').first.fill('SYNTH-D2')
            pg.keyboard.press('Enter')
            t = text()
            say('R08b changing the deal identifier after the preview discards it (no Confirm '
                f'button; notice) = {"Confirm and import" not in t} / '
                f'{"the deal identifier changed after the preview" in t}')
            shot('R08b_deal_change_discards_preview')
            up = key('aasc_wb_upload_')
            dele = up.get_by_role('button', name='Remove underwriting_model_synthetic.xlsx')
            dele.first.click()
            pg.wait_for_timeout(800)
            t = text()
            say('R08c clearing the workbook uploader states which workbook is still open = '
                f'{"is still the open workbook" in t and "underwriting_model_synthetic.xlsx" in t}; '
                f'exception banners {exceptions()}')
            shot('R08c_uploader_cleared_identity')
            b.close()
    finally:
        proc.terminate()
        proc.wait(timeout=20)
    open(f'{outdir}/browser_log.txt', 'w').write('\n'.join(log) + '\n')
    return log


if __name__ == '__main__':
    main(*sys.argv[1:])
