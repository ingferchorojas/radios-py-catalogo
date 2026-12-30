#!/usr/bin/env python3
"""Resolve playback for catalog IDs. Audio travels directly from the broadcaster."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from hashlib import sha256
from html import unescape
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
from threading import BoundedSemaphore, Lock
from time import monotonic
import re
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request, urlopen

from build import BRAND, CATALOG, cards, is_listed, safe_url, slug, station_page, validate

DESDE = 'www.desdeparaguay.com'
ASPEN = 'www.radioaspen.com.py'
HLS_PATH = '/movaspen/movaspen.stream/playlist.m3u8'
ALREADY_HLS = re.compile(r'\.(?:m3u8)(?:[?#]|$)', re.I)


def provider_endpoint(value):
    if not safe_url(value):
        return False
    p = urlsplit(value)
    return (p.netloc == p.hostname and (p.hostname.endswith('.desdeparaguay.net')
            or p.hostname == 'www.desde-paraguay.com') and not p.fragment
            and p.path.endswith('/playlist.m3u8'))


class ProviderRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        if not safe_url(new_url) or urlsplit(new_url).netloc != urlsplit(request.full_url).netloc:
            raise ValueError('Redirección fuera del proveedor')
        return super().redirect_request(request, response, code, message, headers, new_url)


def resolve(stream):
    source = stream['url']
    provider = stream.get('resolver')
    p = urlsplit(source)
    if provider == 'desdeparaguay':
        expected = stream.get('endpoint', '')
        if (p.netloc != DESDE or not re.fullmatch(r'/[a-z0-9-]+', p.path)
                or p.query or p.fragment or not provider_endpoint(expected)):
            raise ValueError('Fuente de transmisión inválida')
    elif provider == 'aspen':
        if p.netloc != ASPEN or p.path != '/' or p.query or p.fragment:
            raise ValueError('Fuente de transmisión inválida')
    else:
        raise ValueError('Transmisión sin resolución')
    request = Request(source, headers={'User-Agent': 'Mozilla/5.0', 'Cache-Control': 'no-cache'})
    with build_opener(ProviderRedirect()).open(request, timeout=6) as response:
        text = response.read(1_500_000).decode('utf-8', errors='replace')
    if provider == 'aspen':
        match = re.search(r'https://rds3\.desdeparaguay\.net' + re.escape(HLS_PATH) + r'[^"\x27\s<>]*', text)
        if match and provider_endpoint(url := unescape(match[0])):
            return url
    else:
        expected_parts = urlsplit(expected)
        matches = []
        for match in re.findall(r'dsdpyStream[01]\s*=\s*["\x27](https:[^"\x27]+)', text):
            candidate = unescape(match)
            if provider_endpoint(candidate) and urlsplit(candidate).path == expected_parts.path:
                if urlsplit(candidate).netloc == expected_parts.netloc:
                    return candidate
                matches.append(candidate)
        if matches:
            return matches[0]
    raise ValueError('La fuente no publicó el enlace esperado')


@lru_cache(maxsize=3)
def read_stations(path):
    return index_catalog(path.read_bytes())


def index_catalog(raw):
    stations = validate(json.loads(raw))
    return {station['id']: station for station in stations}


class Catalog:
    def __init__(self, published, live=False):
        self.published = published
        self.live = live
        self.last_good = None
        self.next_attempt = 0
        self.lock = Lock()

    def stations(self):
        if self.live and monotonic() >= self.next_attempt and self.lock.acquire(blocking=False):
            try:
                if monotonic() >= self.next_attempt:
                    self.next_attempt = monotonic() + 30
                    request = Request(CATALOG, headers={'User-Agent': BRAND, 'Cache-Control': 'no-cache'})
                    try:
                        with urlopen(request, timeout=4) as response:
                            raw = response.read(2_000_001)
                        if len(raw) > 2_000_000:
                            raise ValueError('Catálogo demasiado grande')
                        self.last_good = index_catalog(raw)
                    except (OSError, ValueError, TypeError, KeyError):
                        pass
            finally:
                self.lock.release()
        return self.last_good or read_stations(self.published.resolve())


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(12)
        super().setup()

    def send_json(self, status, body, *, revalidate=False):
        payload = json.dumps(body, separators=(',', ':')).encode()
        if revalidate:
            tag = '"' + sha256(payload).hexdigest() + '"'
            if self.headers.get('If-None-Match') == tag:
                self.send_response(304)
                self.send_header('ETag', tag)
                self.send_header('Cache-Control', 'no-cache')
                self.end_headers()
                return
        self.send_response(status)
        if revalidate:
            self.send_header('ETag', tag)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-cache' if revalidate else 'no-store')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/api/catalogo' or path.startswith('/api/ficha/'):
            self.serve_directory(path)
            return
        lookup = re.fullmatch(r'/api/emisora/([a-z0-9-]{1,80})(?:/([0-7]))?', path)
        if not lookup:
            self.send_json(404, {'error': 'No encontrado'})
            return
        station_id, index = lookup.groups()
        try:
            station = self.server.catalog.stations().get(station_id)
            streams = station['streams'] if station and is_listed(station) else None
        except (OSError, KeyError, ValueError):
            self.send_json(503, {'error': 'Catálogo no disponible'})
            return
        if streams is None or index is not None and int(index) >= len(streams):
            self.send_json(404, {'error': 'No encontrado'})
            return
        if index is not None:
            try:
                address = resolve(streams[int(index)])
            except (OSError, ValueError):
                self.send_json(502, {'error': 'No se pudo resolver la señal'})
                return
            self.send_json(200, {'url': address})
            return
        choices = []
        for source_index, stream in enumerate(streams):
            if stream.get('resolver'):
                choices.append({'resolve': f'{path}/{source_index}', 'format': 'hls'})
            elif safe_url(stream['url']):
                kind = 'hls' if ALREADY_HLS.search(stream['url']) else stream['format']
                choices.append({'url': stream['url'], 'format': kind})
        self.send_json(200, {'streams': choices})

    def serve_directory(self, path):
        try:
            catalog = self.server.catalog.stations()
            published = read_stations(self.server.catalog.published.resolve()) if path != '/api/catalogo' else {}
        except (OSError, KeyError, ValueError, TypeError):
            self.send_json(503, {'error': 'Catálogo no disponible'})
            return
        stations = sorted((s for s in catalog.values() if is_listed(s)), key=lambda s: (slug(s['name']), s['id']))
        if path == '/api/catalogo':
            departments = sorted({s['department'] for s in stations} - {'Sin confirmar'}, key=slug)
            self.send_json(200, {'html': cards(stations), 'departments': departments}, revalidate=True)
            return
        station = catalog.get(path.removeprefix('/api/ficha/'))
        if station is None or not is_listed(station):
            self.send_json(404, {'error': 'No encontrado'})
            return
        group = [s for s in stations if s['department'] == station['department']]
        related = sorted((s for s in group if s != station), key=lambda s: s['city'] != station['city'])[:6]
        has_department = station['department'] != 'Sin confirmar' and any(
            s['department'] == station['department'] and is_listed(s) for s in published.values()
        )
        body = station_page(station, has_department, related).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


class Server(HTTPServer):
    request_queue_size = 24

    def __init__(self, catalog, port, live=False):
        self.catalog = Catalog(catalog, live)
        self.pool = ThreadPoolExecutor(max_workers=8)
        self.slots = BoundedSemaphore(24)
        super().__init__(('127.0.0.1', port), Handler)

    def process_request(self, request, address):
        # The semaphore caps running and queued work for this site.
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        self.pool.submit(self.handle_in_worker, request, address)

    def handle_in_worker(self, request, address):
        try:
            self.finish_request(request, address)
        except (OSError, ValueError):
            pass
        finally:
            self.shutdown_request(request)
            self.slots.release()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog', type=Path, required=True)
    parser.add_argument('--port', type=int, default=18771)
    parser.add_argument('--live-catalog', action='store_true')
    args = parser.parse_args()
    server = Server(args.catalog, args.port, args.live_catalog)
    server.serve_forever()
