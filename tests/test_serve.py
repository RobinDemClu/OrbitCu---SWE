import threading
import urllib.error
import urllib.request

import pytest

from orbitcu import serve


@pytest.fixture
def server(tmp_path):
    (tmp_path / serve.PAGE).write_text("<html>results</html>")
    srv = serve.make_server(tmp_path, "127.0.0.1", 0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def test_root_opens_results_page(server):
    with urllib.request.urlopen(server + "/") as r:
        assert r.status == 200
        assert b"results" in r.read()
        assert r.headers["Cache-Control"] == "no-cache"


def test_healthz(server):
    with urllib.request.urlopen(server + "/healthz") as r:
        assert r.read() == b"ok\n"


def test_no_escape_from_folder(server):
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(server + "/../../etc/passwd")
    assert e.value.code == 404


def test_post_refused(server):
    req = urllib.request.Request(server + "/", data=b"x", method="POST")
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 501
