"""Browser verification of the AASC Tranche V-A underwriting dashboard (real Streamlit + Chrome,
synthetic data only), including accessibility checks.

Steps: restore the SYNTHETIC Tranche IV browser package (example forecast, explicit synthetic
approvals, APPROVED dependence); generate an approved joint run; run a contractual evaluation;
open the Underwriting dashboard (opt-in) tab: integrated workflow, correlation matrix,
persistence, operating fan charts; path inspection of a defaulted path (replay verified);
credit-risk and lender-economics charts with denominators; hurdle curve; term-sheet edit and
same-path comparison; exact Shapley waterfall with reconciliation; legacy comparison; save the
evaluation, download the workspace package (format 5), restore it and see the saved evaluation
HISTORICAL; a production page still renders. Accessibility: every chart has a text description,
every interactive control in the dashboard has an accessible name, controls are reachable by
keyboard with a visible focus indicator, and axe-core (if installed locally) finds no violation
in the dashboard that is not also present on the existing Contractual evaluation tab.

Usage: python examples/aasc_t5a_browser_check.py [outdir] [chrome-path]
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

UNNAMED_JS = """(panel) => {
  const els = panel.querySelectorAll('button, input, select, textarea, [role="combobox"], '
                                     + '[role="radio"], [role="checkbox"], [role="slider"]');
  const bad = [];
  for (const e of els) {
    if (e.offsetParent === null && e.type !== 'file') continue;
    if (e.type === 'hidden') continue;
    const name = (e.getAttribute('aria-label') || '').trim()
      || (e.getAttribute('aria-labelledby') ? 'labelledby' : '')
      || (e.labels && e.labels.length ? 'label' : '')
      || (e.innerText || '').trim() || (e.getAttribute('title') || '').trim();
    if (!name) bad.push(e.outerHTML.slice(0, 160));
  }
  return {total: els.length, unnamed: bad};
}"""


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def main(outdir='/tmp/aasc_t5a_browser', chrome='/usr/bin/google-chrome'):
    from playwright.sync_api import sync_playwright
    from aasc_t4_browser_check import synthetic_package
    try:
        from axe_playwright_python.sync_playwright import Axe
    except ImportError:
        Axe = None
    os.makedirs(outdir, exist_ok=True)
    pkg_in = f'{outdir}/aasc_t5a_synthetic_input.json'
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
                pg.screenshot(path=f'{outdir}/{name}.png', full_page=False)

            def key(k):
                # exact class for the tranche keys (some are prefixes of others); prefix match
                # for the versioned workspace keys (k() appends a revision counter)
                if k.startswith(('aasc_t5_', 'aasc_t4_')):
                    return pg.locator(f'.st-key-{k}').first
                return pg.locator(f'[class*="st-key-{k}"]').first

            def idle(timeout_ms=120000):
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

            def click(k, timeout_ms=120000):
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
                el = key(k).locator('input').first
                el.fill(value)
                pg.keyboard.press('Enter')
                idle()

            def scroll_to(txt):
                loc = pg.get_by_text(txt).locator('visible=true')
                if loc.count():
                    loc.first.scroll_into_view_if_needed()
                    pg.wait_for_timeout(900)

            def panel():
                return pg.locator('[role="tabpanel"]:visible').first

            pg.goto(f'http://127.0.0.1:{port}', wait_until='networkidle')
            pg.get_by_text('Credit Structuring Workspace').first.wait_for(timeout=30000)
            pg.get_by_label('Your name (recorded with every confirmation)').fill('browser analyst')
            pg.keyboard.press('Enter')
            idle()
            click('sidebar_aasc')
            click('aasc_example_0')
            tab('Provenance and versions')
            pg.locator('[class*="st-key-aasc_pkg_up"] input[type="file"]').first.set_input_files(pkg_in)
            idle()
            click('aasc_pkg_restore_')
            tab('Underwriting dashboard (opt-in)')
            t = text()
            say(f'D1 dashboard before any evaluation explains what to do = '
                f'{"Run a contractual evaluation" in t}; exceptions {exceptions()}')
            tab('Joint dependence preview')
            for name in ('Revenue growth', 'EBITDA margin', 'Reference rate', 'Cash tax rate'):
                pick('aasc_dep_s_drivers', name)
            click('aasc_dep_build_')
            pick('aasc_dep_s_n', '500')
            click('aasc_dep_gen_')
            tab('Contractual evaluation (opt-in)')
            pg.get_by_text('book_value_at_horizon', exact=True).first.click()
            idle()
            key('aasc_t4_use_d').locator('label').first.click()
            idle()
            key('aasc_t4_use_h').locator('label').first.click()
            idle()
            click('aasc_t4_go', 300000)
            t = text()
            say(f'D2 contractual evaluation CURRENT = {"CURRENT evaluation" in t}')
            axe_base = None
            if Axe is not None:
                axe_base = Axe().run(pg)
            tab('Underwriting dashboard (opt-in)')
            t0 = time.time()
            t = text()
            say(f'D3 dashboard rendered in {time.time() - t0:.1f} s with all sections = '
                + str(all(x in t for x in ('1. Integrated workflow', 'Correlation matrix',
                                           'Temporal persistence', 'Operating scenarios',
                                           '2. Path inspection', '3. Credit risk',
                                           '4. Lender economics', 'Hurdle achievement',
                                           '5. Term-sheet editor', '6. Financing attribution',
                                           '7. Saved evaluations',
                                           '8. Legacy stochastic comparison')))
                + f'; CURRENT = {"CURRENT: issued by evaluate()" in t}; exceptions {exceptions()}')
            charts = panel().locator('[data-testid="stVegaLiteChart"]').count()
            descr = t.count('Chart description:')
            say(f'D4 accessibility: {charts} charts, {descr} text descriptions (one per chart) = '
                f'{charts == descr and charts > 0}; each chart has a data-table expander = '
                f'{t.count("Data table (text alternative)") >= charts}')
            res = panel().evaluate(UNNAMED_JS)
            say(f'D5 accessibility: {res["total"]} interactive controls in the dashboard, '
                f'without an accessible name: {len(res["unnamed"])} {res["unnamed"][:3]}')
            pg.get_by_role('tab', name='Underwriting dashboard (opt-in)').first.focus()
            seen, outlines = set(), 0
            for _ in range(25):
                pg.keyboard.press('Tab')
                info = pg.evaluate("""() => { const e = document.activeElement;
                    let vis = false, n = e;
                    for (let i = 0; i < 4 && n; i++, n = n.parentElement) {
                      const s = getComputedStyle(n);
                      if ((s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0)
                          || s.boxShadow !== 'none') { vis = true; break; }
                    }
                    return [e.tagName + (e.getAttribute('aria-label') || e.innerText || '')
                            .slice(0, 30), vis || e.matches(':focus-visible')] }""")
                seen.add(info[0])
                outlines += bool(info[1])
            say(f'D6 keyboard: 25 Tab presses reached {len(seen)} distinct controls; '
                f'{outlines} of 25 focus stops with a focus indicator (outline / box-shadow on '
                f'the control or a wrapper, or :focus-visible)')
            shot('D6_keyboard_focus')
            if Axe is not None:
                axe_dash = Axe().run(pg)
                base_rules = {v['id'] for v in axe_base.response['violations']}
                dash = {v['id']: len(v['nodes']) for v in axe_dash.response['violations']}
                new = {k: v for k, v in dash.items() if k not in base_rules}
                say(f'D7 axe-core: dashboard violations by rule {dash}; on the existing '
                    f'Contractual evaluation tab {sorted(base_rules)}; new in the dashboard: '
                    f'{new or "none"}')
                json.dump(axe_dash.response['violations'], open(f'{outdir}/axe_dashboard.json',
                                                                'w'), indent=1)
            else:
                say('D7 axe-core not installed: automated rule check NOT performed')
            shot('D3_workflow')
            scroll_to('Operating scenarios')
            shot('D3b_operating_scenarios')
            key('aasc_t5_path_filter').get_by_text('defaulted', exact=True).first.click()
            idle()
            t = text()
            say(f'D8 path inspection of a defaulted path: replay verified = '
                f'{"replay verified = True" in t}; default year shown = '
                f'{"Default year:" in t and "Default year: **None**" not in t}')
            scroll_to('2. Path inspection')
            shot('D8_path_inspection')
            scroll_to('3. Credit risk')
            shot('D9_credit_risk')
            say(f'D9 credit charts: CONDITIONAL default-set label = '
                f'{"CONDITIONAL on borrower default" in t}; Wilson note = {"Wilson" in t}')
            scroll_to('4. Lender economics')
            shot('D10_lender_economics')
            scroll_to('Hurdle achievement')
            shot('D10b_hurdle')
            say(f'D10 lender economics: IRR denominators and status counts shown = '
                f'{"IRR status counts" in t}; hurdle curve described = '
                f'{"Share of paths whose IRR is at or above" in t}')
            pick('aasc_t5_edit_facility', 'first_lien_tl')
            pick('aasc_t5_edit_field', 'interest/cash_spread')
            fill('aasc_t5_edit_value', '0.0600')
            click('aasc_t5_edit_add')
            pick('aasc_t5_edit_facility', 'first_lien_tl')
            pick('aasc_t5_edit_field', 'amortization/pct_of_original_per_year')
            fill('aasc_t5_edit_value', '0.0500')
            click('aasc_t5_edit_add')
            click('aasc_t5_compare', 300000)
            t = text()
            say(f'D11 edited term sheet evaluated on identical paths: '
                f'{"identical operating paths" in t}; CURRENT comparison = '
                f'{"CURRENT comparison" in t}; exceptions {exceptions()}')
            scroll_to('Changed terms')
            shot('D11_term_sheet_comparison')
            click('aasc_t5_attribute', 300000)
            t = text()
            say(f'D12 exact Shapley waterfall: reconciliation passed = '
                f'{"Reconciliation passed" in t and "FAILED" not in t}; exceptions {exceptions()}')
            scroll_to('6. Financing attribution')
            pg.wait_for_timeout(2500)
            shot('D12_waterfall')
            fill('aasc_t5_legacy_n', '500')
            t0 = time.time()
            click('aasc_t5_legacy', 300000)
            t = text()
            say(f'D13 legacy comparison ({time.time() - t0:.1f} s): independent samples label = '
                f'{"independent samples, not paired" in t}; Newcombe = {"Newcombe" in t}; '
                f'exceptions {exceptions()}')
            scroll_to('8. Legacy stochastic comparison')
            shot('D13_legacy_comparison')
            click('aasc_t5_save')
            t = text()
            say(f'D14 evaluation saved; saved table shows CURRENT = '
                f'{"Saved. The workspace package" in t and "CURRENT" in t}')
            scroll_to('7. Saved evaluations')
            shot('D14_saved')
            tab('Provenance and versions')
            with pg.expect_download() as dl:
                key('aasc_dl_pkg').locator('button').first.click()
            pkg_out = f'{outdir}/aasc_t5a_package.json'
            dl.value.save_as(pkg_out)
            doc = json.load(open(pkg_out))
            say(f'D15 package downloaded: format {doc["format"]}, saved evaluations '
                f'{len(doc["contractual_evaluations"])}, size '
                f'{os.path.getsize(pkg_out) / 2 ** 20:.2f} MiB')
            pg.locator('[class*="st-key-aasc_pkg_up"] input[type="file"]').first.set_input_files(pkg_out)
            idle()
            t0 = time.time()
            click('aasc_pkg_restore_', 300000)
            t = text()
            say(f'D16 package restored with replay in {time.time() - t0:.1f} s: note = '
                f'{"restored by full deterministic replay" in t}; exceptions {exceptions()}')
            tab('Underwriting dashboard (opt-in)')
            pick('aasc_t5_view', 'saved')
            t = text()
            say(f'D17 the restored saved evaluation is HISTORICAL and read-only = '
                f'{"HISTORICAL: restored record" in t and "read-only" in t}; exceptions '
                f'{exceptions()}')
            shot('D17_restored_historical')
            pg.get_by_text('2. Operating forecast').first.click()
            idle()
            say(f'D18 a production workflow page renders afterwards; exception banners '
                f'{exceptions()}')
            b.close()
    finally:
        proc.terminate()
        proc.wait(timeout=20)
    open(f'{outdir}/browser_log.txt', 'w').write('\n'.join(log) + '\n')
    return log


if __name__ == '__main__':
    main(*sys.argv[1:])
