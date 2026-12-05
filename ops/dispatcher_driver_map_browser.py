"""Isolated browser regression for both directions of the dispatcher driver link.

Run with Python that provides Flask and Playwright:
  python ops/dispatcher_driver_map_browser.py /path/to/chrome-headless-shell
No real driver records, API requests, map token or live server are used.
"""
import json
from pathlib import Path
import re
import sys

from flask import Flask, render_template_string
from playwright.sync_api import expect, sync_playwright

PAGE = (Path(__file__).resolve().parents[1] / "pd_dispatcher_mapbox.html").read_text(encoding="utf-8")
MAP_STUBS = """
window.lastFocus=null;
const chain=()=>({on(){return this},addTo(){return this},remove(){}});
class VectorMap {
  constructor(){this.touchZoomRotate={disableRotation(){}};this.touchPitch={disable(){}};}
  on(name,callback){if(name==='load')setTimeout(callback,0);return this;}
  addControl(){} resize(){} remove(){}
  easeTo(opts){window.lastFocus={map:'vector',point:opts.center};}
}
class Marker {
  constructor(opts){this.el=opts.element;}
  addTo(){document.getElementById('glMap').append(this.el);return this;}
  setLngLat(){return this;} setRotation(){return this;}
  remove(){this.el.remove();}
}
window.mapboxgl={Map:VectorMap,Marker,NavigationControl:class{},supported:()=>true};
window.L={
  map(){return {invalidateSize(){},setView(point){window.lastFocus={map:'raster',point};return this;}};},
  control:{zoom:chain},tileLayer:chain,divIcon:opts=>opts,
  marker(point,opts){
    const el=document.createElement('div');el.className=opts.icon.className;
    el.innerHTML=opts.icon.html;
    return {addTo(){document.getElementById('rasterMap').append(el);return this;},
      bindTooltip(){return this;},getElement(){return el;},setLatLng(){},remove(){el.remove();}};
  }
};
"""
def synthetic_page(vector):
    app = Flask(__name__)
    with app.app_context():
        page = render_template_string(PAGE, test_sync_enabled=True, gps_sync_enabled=True,
            authenticated=True, csrf="qa-fixture", mapbox_token="pk.fixture" if vector else "")
    page = re.sub(r'<script[^>]+src="[^"]+"[^>]*></script>', '', page)
    page = re.sub(r'<link[^>]+href="https://[^"]+"[^>]*>', '', page)
    return page.replace("<head>", "<head><script>"+MAP_STUBS+"</script>", 1)

def check(browser, vector, width):
    page = browser.new_page(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    failures = []
    page.on("pageerror", lambda error: failures.append(str(error)))
    state = {"value": {
        "trips": [], "autopilot": False,
        "pilots": [
            {"id":"pilot_test","online":True,"position":[54.68,25.27]},
            {"id":"pilot_test_2","online":True,"position":[54.71,25.31]},
        ],
    }}
    def dispatch(route):
        path = route.request.url
        if path.endswith("/dispatch/map?queue=test"):
            route.fulfill(content_type="text/html; charset=utf-8", body=synthetic_page(vector))
        elif path.endswith("/dispatch/test-sync/state"):
            if state["value"] is None:
                route.fulfill(status=503, content_type="application/json", body="{}")
            else:
                route.fulfill(content_type="application/json", body=json.dumps(state["value"]))
        else:
            route.abort()
    page.route("**/*", dispatch)
    page.goto("http://pd-dispatcher-fixture.invalid/dispatch/map?queue=test")
    marker = page.get_by_role("button", name="Тестовый пилот 2 · На линии")
    marker.wait_for()
    if vector:
        marker.press("Enter")
    else:
        marker.click()
    other = page.locator("#otherPilots .driver-card-selected")
    expect(other).to_contain_text("Тестовый пилот 2")
    expect(page.locator("#pilotName").locator("..")).not_to_have_class(re.compile("driver-card-selected"))
    other.get_by_role("button", name="Показать на карте").click()
    coord = [25.31,54.71] if vector else [54.71,25.31]
    page.wait_for_function("(point) => JSON.stringify(window.lastFocus?.point)===JSON.stringify(point)", arg=coord)
    assert page.evaluate("window.lastFocus.map") == ("vector" if vector else "raster")
    if width <= 650:
        expect(page.locator("#peoplePanel")).to_be_hidden()
        page.get_by_role("button", name="Пилоты и пассажиры").click()
    state["value"]["pilots"][1].update(online=False, position=None)
    expect(other.get_by_role("button", name="Не на линии")).to_be_disabled()
    expect(marker).to_have_count(0)
    state["value"]["pilots"][1].update(online=True, position=[54.73,25.34])
    expect(other.get_by_role("button", name="Показать на карте")).to_be_enabled()
    state["value"] = None
    expect(other.get_by_role("button", name="Нет свежей точки GPS")).to_be_disabled()
    expect(marker).to_have_count(0)
    assert not failures, failures
    page.close()

if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=sys.argv[1] if len(sys.argv) > 1 else None,
            args=["--no-sandbox"],
        )
        check(browser, True, 1280)
        check(browser, False, 390)
        browser.close()
    print("PASS: Mapbox and Leaflet navigation; exact driver; offline and sync-loss; mobile panel.")

