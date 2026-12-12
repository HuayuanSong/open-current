"""Forecast journeys, honest failure states, keyboard use and responsive layout."""
import argparse
import copy
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urlparse
from urllib.request import urlopen
from playwright.sync_api import sync_playwright, expect

ROOT=Path(__file__).resolve().parents[1]
URL=os.environ.get('GRID_TEST_URL','http://127.0.0.1:4322/')
OUT=ROOT/'test-results'

def selected_payload(source,target='wind',area='DK2'):
    wind=source.get('windOutlook')
    if target != 'wind' or not wind:
        return source
    if regional := wind.get('latestByArea',{}).get(area):
        wind = {**wind,'latest':regional}
    if wind.get('latest') and source.get('latest'):
        end = datetime.fromisoformat(wind['latest']['times'][-1]).timestamp()
        fallback_end = datetime.fromisoformat(source['latest']['times'][-1]).timestamp()
        if end <= time.time() < fallback_end:
            return source
    return wind if wind.get('latest') else source

def has_range(source,area,target):
    record=selected_payload(source,target,area).get('latest') or {}
    band=record.get('ranges',{}).get('areas',{}).get(area,{}).get(target,{})
    return any(lo is not None and hi is not None for lo,hi in zip(band.get('lower',[]),band.get('upper',[])))

def check():
    OUT.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.environ.get('PLAYWRIGHT_EXECUTABLE_PATH'))
        page=browser.new_page(viewport={'width':1440,'height':1050},reduced_motion='reduce')
        errors=[];external=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.on('request',lambda request:external.append(request.url) if request.url.startswith('http') and urlparse(request.url).netloc!=urlparse(URL).netloc else None)
        page.goto(URL+'#forecasts',wait_until='networkidle')
        source=page.request.get(URL+'data/forecasts.json').json()
        assert source['latest'], 'Real forecast required for deployment'
        expect(page.locator('#forecast-stats>div')).to_have_count(3)
        assert page.locator('.forecast-predicted').get_attribute('d')
        if not has_range(source,'DK2','wind'):
            expect(page.locator('#forecast-range-toggle')).to_be_disabled()
            expect(page.locator('.forecast-range-band')).to_have_count(0)
        page.locator('[data-forecast-target="solar"]').click()
        expect(page.locator('#forecast-range-toggle')).to_be_checked()
        expect(page.locator('.forecast-range-band')).to_have_count(1)
        page.locator('#forecast-range-toggle').uncheck()
        expect(page.locator('.forecast-range-band')).to_have_count(0)
        page.reload(wait_until='networkidle')
        expect(page.locator('#forecast-range-toggle')).not_to_be_checked()
        page.locator('[data-forecast-target="solar"]').click()
        page.locator('#forecast-range-toggle').check()
        expect(page.locator('.forecast-range-band')).to_have_count(1)
        page.locator('[data-forecast-target="wind"]').click()
        page.locator('#forecasts').screenshot(path=str(OUT/'forecasts-desktop.png'))
        for area in ['DK2','DK1']:
            page.locator(f'[data-forecast-area="{area}"]').click()
            for target in ['solar','load','wind']:
                page.locator(f'[data-forecast-target="{target}"]').click()
                expect(page.locator(f'[data-forecast-target="{target}"]')).to_have_attribute('aria-pressed','true')
                assert page.locator('.forecast-predicted').get_attribute('d')
                present=has_range(source,area,target)
                expect(page.locator('.forecast-range-band')).to_have_count(int(present))
                if not present:expect(page.locator('#forecast-range-toggle')).to_be_disabled()
                live=selected_payload(source,target,area).get('performance',{}).get(area,{}).get(target,{})
                undercoverage=(live.get('rangeHours',0)>=24 and live.get('rangeOrigins',0)>=3
                    and isinstance(live.get('rangeCoverage'),(int,float)) and live['rangeCoverage']<.75)
                assert page.locator('#forecast-range-note').evaluate('(el)=>el.classList.contains("undercoverage")')==(undercoverage and present)
                if target=='solar':expect(page.locator('#forecast-range-note')).to_contain_text('Daylight only')
                if target=='load':
                    expect(page.locator('#forecast-explanation')).to_be_visible()
                    if not page.locator('#forecast-explanation').evaluate('(el)=>el.open'):
                        page.locator('#forecast-explanation summary').click()
                    expect(page.locator('.forecast-explanation-content')).to_contain_text('LightGBM tree component')
                    for item in source['latest']['explanations']['areas'][area]['load']:
                        if source['latest']['times'][item['lead']-1] <= source['latest']['issuedAt']: continue
                        page.locator('#forecast-explanation-hour').select_option(str(item['lead']))
                        if item['status']=='ready':expect(page.locator('.forecast-contribution')).to_have_count(5)
                        else:expect(page.locator('#forecast-explanation-status')).to_contain_text('changes too much')
                else:expect(page.locator('#forecast-explanation')).to_be_hidden()
        page.locator('#forecast-chart').focus()
        page.keyboard.press('ArrowRight')
        expect(page.locator('#forecast-tooltip')).to_be_visible()
        page.keyboard.press('Escape')
        expect(page.locator('#forecast-tooltip')).to_be_hidden()
        with page.expect_download() as download:
            page.locator('#forecast-download').click()
        saved=json.loads(Path(download.value.path()).read_text())
        wind=selected_payload(source)
        assert saved['issuedAt']==wind['latest']['issuedAt']
        assert len(saved['times'])==48
        assert saved['ranges']['issuedAt']==saved['issuedAt']
        page.locator('[data-forecast-view="comparison"]').click()
        if page.locator('[data-forecast-comparison-model="current"]').is_visible():
            page.locator('[data-forecast-comparison-model="current"]').click()
        pair=source.get('windComparison',{}).get('DK2',{}).get('comparison')
        comparison=pair['current'] if pair else (source.get('windOutlook') or source).get('comparison')
        if comparison:
            expect(page.locator('#forecast-timing')).to_contain_text('Comparing the forecast issued')
        else:
            expect(page.locator('#forecast-empty')).to_be_visible()
            expect(page.locator('#forecast-download')).to_be_disabled()
        if not comparison or not comparison.get('ranges'):
            expect(page.locator('.forecast-range-band')).to_have_count(0)
        page.locator('[data-forecast-view="outlook"]').click()
        for width in [390,768,1024]:
            page.set_viewport_size({'width':width,'height':844})
            page.wait_for_timeout(200)
            assert not page.evaluate('document.documentElement.scrollWidth > innerWidth'), f'Overflow at {width}px'
            page.locator('#forecasts').screenshot(path=str(OUT/f'forecasts-{width}.png'))
            page.locator('[data-forecast-target="load"]').click()
            if not page.locator('#forecast-explanation').evaluate('(el)=>el.open'):page.locator('#forecast-explanation summary').click()
            assert not page.evaluate('document.documentElement.scrollWidth > innerWidth'),f'Explanation overflow at {width}px'
            page.locator('#forecasts').screenshot(path=str(OUT/f'forecasts-explanation-{width}.png'))
            page.locator('[data-forecast-target="wind"]').click()
        page.locator('.forecast-methodology summary').click()
        expect(page.locator('.forecast-methodology')).to_have_attribute('open','')
        # Simulate source failure without altering any published forecasts.
        delayed=copy.deepcopy(source);delayed['status']='delayed'
        if delayed.get('windOutlook'):delayed['windOutlook']['status']='delayed'
        page.route('**/data/forecasts.json',lambda route:route.fulfill(json=delayed))
        page.reload(wait_until='networkidle')
        expect(page.locator('#forecast-status')).to_contain_text('Update delayed')
        assert page.locator('.forecast-predicted').get_attribute('d')
        page.unroute('**/data/forecasts.json')
        unavailable=copy.deepcopy(source);unavailable.update(latest=None,comparison=None,status='unavailable')
        if unavailable.get('windOutlook'):unavailable['windOutlook'].update(latest=None,latestByArea={},comparison=None,status='unavailable')
        page.route('**/data/forecasts.json',lambda route:route.fulfill(json=unavailable))
        page.reload(wait_until='networkidle')
        expect(page.locator('#forecast-empty')).to_be_visible()
        expect(page.locator('#forecast-download')).to_be_disabled()
        expect(page.locator('#forecast-range-toggle')).to_be_disabled()
        assert not errors, errors
        assert not external,external
        print(json.dumps({'forecastBrowser':'passed','viewports':[390,768,1024,1440],
            'checks':['six series','range toggle and persistence','daylight gaps','demand explanations','keyboard','download','comparison','delayed','unavailable','responsive','no external requests']}))
        browser.close()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--serve',action='store_true');args=parser.parse_args()
    server=None
    try:
        if args.serve:
            server=subprocess.Popen([sys.executable,'-m','http.server','4322','--bind','127.0.0.1','--directory',str(ROOT/'dist')],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            for _ in range(50):
                try:
                    with urlopen(URL,timeout=1):break
                except OSError:time.sleep(.1)
        check()
    finally:
        if server:server.terminate();server.wait(timeout=10)
