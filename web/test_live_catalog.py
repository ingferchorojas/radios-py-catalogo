import copy
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from build import render
from resolve import Server


class LiveCatalogTest(unittest.TestCase):
    def test_new_station_plays_before_publication_and_survives_upstream_failure(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'catalog.json'
            station = json.loads((Path(__file__).parent.parent / 'catalog.json').read_text())['stations'][0]
            path.write_text(json.dumps({'version': 1, 'stations': [station]}))
            added = copy.deepcopy(station)
            added.update(id='prueba-en-vivo', name='Emisora de prueba <b>')
            unavailable = copy.deepcopy(station)
            unavailable.update(id='prueba-no-disponible', name='Prueba no disponible', availability={'status': 'unavailable'})
            catalog = {'version': 1, 'stations': [station, added, unavailable]}
            payload = json.dumps(catalog).encode()
            rendered = Path(tmp) / 'public'
            rendered.mkdir()
            render(rendered, catalog, payload)
            self.assertNotIn(unavailable['id'], (rendered / 'index.html').read_text())
            self.assertNotIn(unavailable['id'], (rendered / 'sitemap.xml').read_text())
            self.assertIn('noindex, follow', (rendered / 'emisoras' / unavailable['id'] / 'index.html').read_text())
            server = Server(path, 0, live=True)
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            origin = f'http://127.0.0.1:{server.server_port}'
            try:
                with patch('resolve.urlopen', return_value=io.BytesIO(payload)) as upstream:
                    with urlopen(origin + '/api/catalogo') as response:
                        listing = json.load(response)
                        tag = response.headers['ETag']
                    with self.assertRaises(HTTPError) as unchanged:
                        urlopen(Request(origin + '/api/catalogo', headers={'If-None-Match': tag}))
                    self.assertEqual(unchanged.exception.code, 304)
                    self.assertIn('/emisoras/prueba-en-vivo/', listing['html'])
                    self.assertNotIn(unavailable['id'], listing['html'])
                    for route in ('emisora', 'ficha'):
                        with self.assertRaises(HTTPError) as hidden:
                            urlopen(f"{origin}/api/{route}/{unavailable['id']}")
                        self.assertEqual(hidden.exception.code, 404)
                    self.assertIn('Emisora de prueba &lt;b&gt;', listing['html'])
                    self.assertNotIn('Emisora de prueba <b>', listing['html'])
                    self.assertTrue(json.load(urlopen(origin + '/api/emisora/prueba-en-vivo'))['streams'])
                    self.assertEqual(urlopen(origin + '/api/ficha/prueba-en-vivo').status, 200)
                    upstream.assert_called_once()
                server.catalog.next_attempt = 0
                with patch('resolve.urlopen', side_effect=OSError('sin conexión')):
                    self.assertEqual(json.load(urlopen(origin + '/api/catalogo')), listing)
                server.catalog.next_attempt = 0
                with patch('resolve.urlopen', return_value=io.BytesIO(b'[]')):
                    self.assertEqual(json.load(urlopen(origin + '/api/catalogo')), listing)
            finally:
                server.shutdown()
                thread.join()
                server.pool.shutdown()
                server.server_close()


if __name__ == '__main__':
    unittest.main()
