"""Transfer QA UI regression with intercepted in-memory orders only."""
import os
from threading import Thread

from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from pd_transfer_hosted_qa_wsgi import application
HINT = "/?tgWebAppStartParam=transfer-pg-qa"

def test_theme_browser(monkeypatch):
    cfg = {'PD_TRANSFER_PG_QA':'1','PD_PAYMENT_MODE':'disabled','PD_NATIVE_SMS_LIVE':'NO',
           'PD_TRANSFER_TESTER_ID':'101','PD_TRANSFER_PG_HOST':'localhost',
           'PD_TRANSFER_PG_INSTANCE':'680ba998-fd33-4e8e-86c1-c8c1f87d2e97',
           'PD_TRANSFER_PG_DSN':'host=localhost port=5432 dbname=private_drive_test user=transfer_qa_runtime password=fixture sslmode=verify-full sslrootcert=/tmp/fixture'}
    for k,v in cfg.items(): monkeypatch.setenv(k,v)
    server=make_server('127.0.0.1',0,application)
    Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv('PD_TEST_CHROMIUM'), args=['--no-sandbox'])
            for mode in ('light','dark'):
                rgb='rgb(244, 244, 245)' if mode=='dark' else 'rgb(24, 24, 27)'
                for scenario in ('ready','existing','denied','offline','saved'):
                    page=browser.new_page(viewport={'width':320,'height':650},
                                          color_scheme='dark' if mode=='light' else 'light')
                    requests=[]
                    errors=[]
                    page.on('pageerror',lambda e: errors.append(str(e)))
                    page.route('https://telegram.org/**',lambda r:r.fulfill(content_type='application/javascript',
                        body="window.Telegram={WebApp:{colorScheme:"+repr(mode)+",ready(){},onEvent(_,cb){window.changeTheme=cb}}};"))
                    order_id='ba61b03a-0000-4000-8000-000000000001'
                    def fixture(route):
                        method=route.request.method
                        requests.append(method)
                        status=401 if scenario=='denied' else 503 if scenario=='offline' else 200
                        payload=({'reason':'tester_mismatch'} if status==401 else {} if status==503 else
                         {'order_id':order_id,'paid':False} if method=='POST' else
                         {'orders':[{'order_id':order_id}]} if scenario=='existing' else {'orders':[]})
                        route.fulfill(status=status,json=payload)
                    page.route('**/transfer-pg-qa/qa/order',fixture)
                    with page.expect_response('**/transfer-pg-qa/qa.css') as pending:
                        response=page.goto(f'http://127.0.0.1:{server.server_port}'+HINT)
                    assert pending.value.ok and pending.value.headers['content-type'].startswith('text/css')
                    assert "default-src 'self'" in response.headers['content-security-policy']
                    statuses={'ready':'Тестовая очередь готова.', 'saved':'Тестовая очередь готова.',
                              'existing':'Последний тестовый заказ: '+order_id,
                              'denied':'Этот аккаунт Telegram не добавлен к тесту Transfer (T5).',
                              'offline':'Тестовая база недоступна.'}
                    page.get_by_text(statuses[scenario],exact=True).wait_for()
                    status=page.locator('#status')
                    button=page.locator('#submit')
                    assert status.evaluate('(e)=>getComputedStyle(e).color')==rgb
                    assert page.locator('body').evaluate('(e)=>getComputedStyle(e).backgroundColor')==(
                        'rgb(24, 24, 27)' if mode=='dark' else 'rgb(255, 255, 255)')
                    if scenario in ('denied','offline'):
                        assert not button.is_visible()
                    else:
                        assert button.is_visible()
                        assert button.evaluate('(e)=>getComputedStyle(e).backgroundColor')=='rgb(255, 213, 70)'
                    if scenario=='saved':
                        button.click()
                        page.get_by_text('Тестовый заказ № '+order_id+' · без оплаты.',exact=True).wait_for()
                        assert button.is_disabled()
                        assert button.evaluate('(e)=>getComputedStyle(e).color')=='rgb(22, 18, 9)'
                    if scenario=='existing':
                        page.evaluate("()=>{Telegram.WebApp.colorScheme="+repr('light' if mode=='dark' else 'dark')+";changeTheme()}")
                        assert status.evaluate('(e)=>getComputedStyle(e).color')!=rgb
                    assert requests==(['GET','POST'] if scenario=='saved' else ['GET'])
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth') and not errors
                    page.close()
            browser.close()
    finally:
        server.shutdown()
