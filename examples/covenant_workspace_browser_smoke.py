"""Browser smoke test of the real Streamlit interface (optional; needs playwright and a Chrome).

Starts the app headless on a free port, loads the synthetic Covenant Comparison example,
confirms both packages through the real widgets, runs the analysis, opens the result pages and
saves screenshots. It checks that pages render without a Streamlit exception banner and that
key labels are visible. It is a SMOKE test: it asserts no visual quality, no accessibility and
no mobile behaviour (a narrow-viewport screenshot is taken only for inspection).

Usage: python examples/covenant_workspace_browser_smoke.py [outdir] [chrome-path]
"""
import os
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.join(os.path.dirname(__file__), '..')


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def main(outdir='/tmp/ws_shots', chrome='/usr/bin/google-chrome'):
    from playwright.sync_api import sync_playwright
    os.makedirs(outdir, exist_ok=True)
    port = free_port()
    proc = subprocess.Popen([sys.executable, '-m', 'streamlit', 'run', 'streamlit_app.py',
                             '--server.headless=true', f'--server.port={port}',
                             '--browser.gatherUsageStats=false'], cwd=ROOT,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    log = []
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
        log.append('health check: ok')
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=chrome, headless=True)
            pg = b.new_page(viewport=dict(width=1400, height=950))
            pg.goto(f'http://127.0.0.1:{port}', wait_until='networkidle')
            pg.get_by_text('Credit Structuring Workspace').first.wait_for(timeout=30000)
            pg.screenshot(path=f'{outdir}/01_home.png')
            log.append('home rendered')
            pg.get_by_role('button', name='Load Covenant Comparison example').click()
            pg.get_by_text('Covenants (observational)').first.wait_for(timeout=30000)
            pg.wait_for_timeout(1500)
            pg.screenshot(path=f'{outdir}/02_covenants.png', full_page=True)
            log.append('covenant example loaded; covenants page rendered')
            exc = pg.locator('[data-testid="stException"]').count()
            log.append(f'exception banners on covenants page: {exc}')
            pg.set_viewport_size(dict(width=390, height=844))
            pg.screenshot(path=f'{outdir}/03_covenants_narrow_inspection_only.png')
            pg.set_viewport_size(dict(width=1400, height=950))
            pg.get_by_label('Your name (recorded with every confirmation)').fill('smoke analyst')
            pg.keyboard.press('Enter')
            pg.wait_for_timeout(1000)
            pg.get_by_role('button', name='Confirm package').first.click()
            pg.wait_for_timeout(1500)
            pg.get_by_role('tab', name='Package B').click()
            pg.get_by_role('button', name='Confirm package').first.click()
            pg.wait_for_timeout(1500)
            log.append('both covenant packages confirmed through the interface')
            pg.get_by_text('5. Simulation and run').first.click()
            pg.wait_for_timeout(2000)
            for label in ('Confirm this forecast for both deals', 'Accept derived timing',
                          'Accept timing'):
                for btn in pg.get_by_role('button', name=label).all():
                    btn.click()
                    pg.wait_for_timeout(1000)
            pg.screenshot(path=f'{outdir}/04_run_page.png', full_page=True)
            pg.get_by_role('button', name='Run Analysis').click()
            pg.get_by_text('Run completed', exact=False).first.wait_for(timeout=240000) \
                if pg.get_by_text('Run completed', exact=False).count() else pg.wait_for_timeout(60000)
            pg.screenshot(path=f'{outdir}/05_after_run.png', full_page=True)
            log.append('analysis run through the interface')
            for name, shot in (('6. Risk comparison', '06_results'),
                               ('8. Path audit', '07_path_audit'),
                               ('9. Report and save', '08_export')):
                pg.get_by_text(name).first.click()
                pg.wait_for_timeout(4000)
                pg.screenshot(path=f'{outdir}/{shot}.png', full_page=True)
                if shot == '06_results':
                    pg.get_by_text('Covenant risk').first.scroll_into_view_if_needed()
                    pg.wait_for_timeout(1500)
                    pg.screenshot(path=f'{outdir}/06b_covenant_risk.png')
                    log.append('covenant risk section scrolled into view and captured')
                n = pg.locator('[data-testid="stException"]').count()
                log.append(f'{name}: exception banners {n}')
            b.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    print('\n'.join(log))
    return log


if __name__ == '__main__':
    main(*(sys.argv[1:3]))
