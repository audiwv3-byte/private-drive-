"""Render QA-only composite. Existing visual and ephemeral QA mounts stay untouched."""
from urllib.parse import parse_qs

from werkzeug.middleware.dispatcher import DispatcherMiddleware

from pd_miniapp_device_style_qa_wsgi import application as visual
from pd_transfer_pg_qa import application as transfer, read_config

from pd_web_order_hosted_qa import application as web_order, is_entry, PREFIX as WEB_PREFIX, HOST as WEB_HOST

PREFIX = '/transfer-pg-qa'
ROUTE = 'transfer-pg-qa'  # routing hint, not an authentication credential
mounted = DispatcherMiddleware(visual, {PREFIX: transfer, WEB_PREFIX: web_order})

def application(environ, start_response):
    if (environ.get('PATH_INFO') == '/' and environ.get('REQUEST_METHOD') in ('GET','HEAD')
        and environ.get('HTTP_HOST') == WEB_HOST and is_entry(environ.get('QUERY_STRING',''))):
        # Original signed Telegram fragment stays in its WebView.
        return mounted(dict(environ, PATH_INFO=WEB_PREFIX+'/telegram'), start_response)
    if (environ.get('PATH_INFO') == '/' and environ.get('REQUEST_METHOD') in ('GET','HEAD')
        and read_config()):
        query = environ.get('QUERY_STRING','')
        if len(query) <= 1024:
            try:
                keys = parse_qs(query, keep_blank_values=True,max_num_fields=16)
            except ValueError:
                keys = {}
            if keys.get('tgWebAppStartParam') == [ROUTE]:
                # Render in place so the Telegram initData fragment stays in the client.
                return transfer(environ,start_response)
    return mounted(environ,start_response)
