from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
import threading
from urllib.request import urlopen
import pytest
from Stellarry_GNAT.web.server_core import Handler


@pytest.mark.parametrize('saved,expected', [(None, 'light'), ('light', 'light'), ('dark', 'dark'), ('invalid', 'light')])
def test_first_html_uses_saved_theme_before_javascript(saved, expected):
    state = SimpleNamespace(root=Path(__file__).resolve().parents[1], settings={'theme': saved})
    handler = type('ThemeHandler', (Handler,), {'state': state})
    server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        for path in ('/?token=test', '/?panel=detail', '/index.html'):
            with urlopen(f'http://127.0.0.1:{server.server_port}{path}') as response:
                html = response.read().decode('utf-8')
                assert f'<html lang="zh-CN" data-theme="{expected}">' in html
                assert f'name="color-scheme" content="{expected}"' in html
                assert response.headers['Cache-Control'] == 'no-store'
    finally:
        server.shutdown()
        server.server_close()
        worker.join()
