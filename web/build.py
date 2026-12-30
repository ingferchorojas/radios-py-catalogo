#!/usr/bin/env python3
"""Generate crawlable pages from the Radios PY catalog and publish atomically."""
import argparse
from collections import defaultdict
from functools import lru_cache
from html import escape
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
import unicodedata
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
ORIGIN = 'https://radiosdeparaguay.rojasmosqueira.com'
CATALOG = 'https://raw.githubusercontent.com/ingferchorojas/radios-py-catalogo/main/catalog.json'
BRAND = 'Radios de Paraguay'
PLAY_STORE = 'https://play.google.com/store/apps/details?id=com.radiospy.app'
DESCRIPTION = 'Escuchá radios del Paraguay en vivo. Encontrá emisoras AM y FM por nombre, ciudad, departamento o frecuencia y escuchalas desde tu navegador.'
SOCIAL = ORIGIN + '/assets/portada-social.jpg'


@lru_cache
def asset_version(name):
    return hashlib.sha256((ROOT / 'assets' / name).read_bytes()).hexdigest()[:12]


def safe_url(value):
    if not isinstance(value, str) or not value.startswith('https://'):
        return False
    p = urlsplit(value)
    return bool(p.hostname and not p.username and not p.password and not any(ord(c) < 33 for c in value))


def validate(catalog):
    stations = catalog.get('stations') if isinstance(catalog, dict) else None
    if not isinstance(stations, list) or catalog.get('version') != 1 or not 1 <= len(stations) <= 500:
        raise ValueError('Catálogo incompatible')
    ids = set()
    for s in stations:
        if not re.fullmatch(r'[a-z0-9-]{1,80}', s['id']) or s['id'] in ids:
            raise ValueError('Identificador de emisora inválido o duplicado')
        ids.add(s['id'])
        for field in ('name', 'city', 'department', 'frequency', 'verifiedAt'):
            if not isinstance(s[field], str) or not s[field] or len(s[field]) >= 160:
                raise ValueError('Metadatos de emisora incompletos')
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', s['verifiedAt']) or s['band'] not in ('AM', 'FM'):
            raise ValueError('Fecha o banda inválida')
        if not isinstance(s['categories'], list) or not all(isinstance(c, str) for c in s['categories']):
            raise ValueError('Categorías inválidas')
        if not all(safe_url(s[k]) for k in ('source', 'website')) or s['logo'] and not safe_url(s['logo']):
            raise ValueError('URL de emisora inválida')
        if not 1 <= len(s['streams']) <= 8:
            raise ValueError('Cantidad de enlaces inválida')
        for stream in s['streams']:
            if stream['format'] not in ('mp3', 'aac', 'hls') or not safe_url(stream['url']):
                raise ValueError('Audio incompatible')
    return stations


def is_listed(station):
    return (station.get("availability") or {}).get("status") != "unavailable"


def slug(value):
    ascii_text = unicodedata.normalize('NFKD', value).encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9]+', '-', ascii_text.lower()).strip('-')


def station_url(s):
    return f"/emisoras/{s['id']}/"


def department_url(name):
    return f'/departamentos/{slug(name)}/'


def json_data(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')


def schema(kind, **properties):
    return {'@context': 'https://schema.org', '@type': kind, **properties}


def crumbs(items):
    data = schema('BreadcrumbList', itemListElement=[
        {'@type': 'ListItem', 'position': index, 'name': name, 'item': ORIGIN + path}
        for index, (name, path) in enumerate(items, 1)])
    links = ''.join(f'<li><a href="{escape(path)}">{escape(name)}</a></li>' for name, path in items[:-1])
    return f'<nav class="crumbs" aria-label="Ruta de navegación"><ol>{links}<li aria-current="page">{escape(items[-1][0])}</li></ol></nav>', data


def page(title, description, path, content, structured=(), image=SOCIAL, index=True, hero=False):
    title, desc, canonical, image = map(escape, (title, description, ORIGIN + path, image))
    robots = 'index, follow, max-image-preview:large' if index else 'noindex, follow'
    canonical_link = f'<link rel="canonical" href="{canonical}">' if index else ''
    schemas = ''.join('<script type="application/ld+json">' + json_data(item) + '</script>' for item in structured)
    image_alt = f'{BRAND} · Estudio de radio' if image == SOCIAL else title
    preload = '<link rel="preload" href="/assets/bricolage.woff2" as="font" type="font/woff2" crossorigin>' if hero else ''
    return f'''<!doctype html>
<html lang="es-PY">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title><meta name="description" content="{desc}"><meta name="robots" content="{robots}">
{canonical_link}
<meta name="theme-color" content="#f7f5fd"><meta name="referrer" content="strict-origin-when-cross-origin">
<meta property="og:type" content="website"><meta property="og:locale" content="es_PY">
<meta property="og:site_name" content="{BRAND}"><meta property="og:title" content="{title}">
<meta property="og:description" content="{desc}"><meta property="og:url" content="{canonical}">
<meta property="og:image" content="{image}"><meta property="og:image:alt" content="{image_alt}">
<meta name="twitter:card" content="{'summary_large_image' if image == SOCIAL else 'summary'}">
<meta name="twitter:title" content="{title}"><meta name="twitter:description" content="{desc}">
<meta name="twitter:image" content="{image}"><meta name="twitter:image:alt" content="{image_alt}">
<link rel="icon" href="/assets/radios-py.png" type="image/png">
{preload}<link rel="stylesheet" href="/assets/site.css?v={asset_version("site.css")}"><script src="/assets/site.js?v={asset_version("site.js")}" defer></script>
{schemas}
</head>
<body>
<a href="#contenido" class="skip">Saltar al contenido</a>
<header class="top"><div class="shell header-inner">
<a class="brand" href="/"><img width="42" height="42" alt="" src="/assets/radios-py.png"><span>{BRAND}</span></a>
<nav aria-label="Navegación principal"><a href="/#catalogo">Emisoras</a><a href="/departamentos/">Departamentos</a></nav>
</div></header>
<main id="contenido" class="shell" tabindex="-1">{content}</main>
<footer class="site-footer shell"><a class="brand" href="/"><img width="33" height="33" alt="" src="/assets/radios-py.png"><span>{BRAND}</span></a><a href="/departamentos/">Explorar por departamento</a><a href="/catalog.json">Catálogo JSON</a><a class="store-link" href="{PLAY_STORE}"><img width="162" height="63" src="/assets/google-play.png" alt="Descargar Radios PY en Google Play" loading="lazy"></a></footer>
<aside class="player" id="player" aria-label="Reproductor de radio" hidden>
<div class="shell player-inner">
<div class="player-station"><div class="player-art" aria-hidden="true"><span id="playing-initial"></span><img id="playing-logo" width="64" height="64" alt="" hidden referrerpolicy="no-referrer"></div>
<div class="player-name"><strong id="playing-name"></strong><span id="playing-status" role="status" aria-live="polite"></span></div></div>
<div class="player-controls">
<span class="equalizer" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span>
<button type="button" class="player-toggle" id="toggle-play" aria-label="Reproducir"><span class="player-icon" aria-hidden="true"></span></button>
</div>
<div class="player-options"><button type="button" class="mute" id="toggle-mute" aria-pressed="false" aria-label="Silenciar"><span class="speaker" aria-hidden="true"></span></button>
<label class="volume-control"><span class="visually-hidden">Volumen</span><input id="volume" type="range" min="0" max="100" value="80"></label>
<button type="button" class="close-player" aria-label="Cerrar reproductor" id="close-player">×</button></div>
<audio id="audio" preload="none" hidden></audio></div>
</aside>
</body></html>'''


def logo(s, size=64, lazy=True):
    picture = (f'<img alt="" src="{escape(s["logo"])}" width="{size}" height="{size}" '
               f'loading="{"lazy" if lazy else "eager"}" decoding="async" referrerpolicy="no-referrer">') if s['logo'] else ''
    return f'<span class="station-logo" aria-hidden="true"><span>{escape(s["name"][:1].upper())}</span>{picture}</span>'


def frequency(s):
    return 'Online' if s['frequency'].casefold() == 'online' else f'{s["frequency"]} {s["band"]}'


def location(s):
    if s['department'] in ('Capital', 'Mundo', 'Sin confirmar'):
        return s['city']
    return s['city'] if s['city'] == s['department'] else f'{s["city"]}, {s["department"]}'


def player_button(s, big=False):
    station_id, name = escape(s['id']), escape(s['name'])
    image = escape(s['logo'] or '')
    if big:
        return f'<button type="button" class="listen" data-play="{station_id}" data-name="{name}" data-logo="{image}" hidden><span class="triangle" aria-hidden="true"></span> Escuchar en vivo</button>'
    return f'<button type="button" class="play" data-play="{station_id}" data-name="{name}" data-logo="{image}" aria-label="Escuchar {name}" hidden><span class="triangle" aria-hidden="true"></span></button>'


def cards(stations):
    markup = []
    for s in stations:
        href, name = escape(station_url(s)), escape(s['name'])
        loc, band = escape(location(s)), escape(s['band'])
        freq = escape(frequency(s))
        terms = escape(' '.join([s['name'], s['city'], s['department'], *s['categories'], s['frequency'], s['band']]))
        markup.append(f'''<li class="station-card" data-card data-terms="{terms}" data-band="{band}" data-department="{escape(s['department'])}">
<a class="station-link" href="{href}">{logo(s)}<span class="station-text"><strong>{name}</strong><span>{loc}</span></span></a>
<span class="frequency">{freq}</span>{player_button(s)}</li>''')
    return '<ul class="station-grid" id="station-list">' + ''.join(markup) + '</ul>'


def directory(stations, departments=None, *, department=None):
    count = len(stations)
    select = ''
    if departments:
        select = '<label>Departamento<select id="department-filter"><option value="">Todos</option>' + ''.join(
            f'<option>{escape(d)}</option>' for d in departments) + '</select></label>'
    return f'''<section class="catalog" id="catalogo" data-live-department="{escape(department or '')}" aria-labelledby="catalog-title">
<div class="section-heading"><h2 id="catalog-title">Emisoras de radio</h2><p id="result-count" role="status" aria-atomic="true">{count} emisoras</p></div>
<form class="filters" id="filters" role="search" aria-label="Filtrar emisoras" hidden>
<label class="search">Buscar emisora<input id="search" type="search" placeholder="Nombre, ciudad o frecuencia" autocomplete="off"></label>
{select}<label>Banda<select id="band-filter"><option value="">Todas</option><option>FM</option><option>AM</option></select></label>
<button id="clear-filters" class="clear" type="reset">Limpiar</button></form>
{cards(stations)}<p class="empty" id="no-results" hidden>No encontramos emisoras con esos filtros.</p></section>'''


def department_name(department):
    return {'Capital': 'Asunción', 'Mundo': 'Internacionales'}.get(department, department)


def department_cards(groups):
    return '<ul class="department-grid">' + ''.join(
        f'<li><a href="{department_url(d)}"><strong>{escape(department_name(d))}</strong><span>{len(items)} {"emisora" if len(items) == 1 else "emisoras"}</span></a></li>'
        for d, items in groups.items()) + '</ul>'


def station_page(s, group, related):
    href, name = station_url(s), s['name']
    freq, loc = frequency(s), location(s)
    label = name if freq == 'Online' else f'{name} {freq}'
    listed = is_listed(s)
    international = s['department'] == 'Mundo'
    origin = (s['city'] or 'el exterior') if international else f'{loc}, Paraguay'
    if listed:
        title = f'{label} en vivo | {BRAND}'
        intro = f'Escuchá {name} en vivo desde {origin}.'
    else:
        title = f'{label} | {BRAND}'
        intro = f'Señal temporalmente no disponible. {name} transmite desde {origin}.'
    details = [freq] if freq != 'Online' else []
    details += [category for category in s['categories'] if category != 'Radio']
    desc = f'{intro} {" · ".join(details)}.' if details else intro
    trail = [('Inicio', '/'), ('Departamentos', '/departamentos/')]
    if group:
        trail.append((department_name(s['department']), department_url(s['department'])))
    trail.append((name, href))
    breadcrumb, breadcrumb_schema = crumbs(trail)
    values = [
        ('Frecuencia', escape(freq)),
        ('Ciudad', escape(s['city'])),
        ('Departamento', escape(s['department'])),
        ('Categorías', escape(', '.join(s['categories']))),
        ('Enlace verificado', f'<time datetime="{escape(s["verifiedAt"])}">{escape(s["verifiedAt"])}</time>'),
    ]
    facts = ''.join(f'<div><dt>{label}</dt><dd>{value}</dd></div>' for label, value in values)
    play = player_button(s, True) if listed else '<a class="listen" href="/#catalogo">Buscar otras emisoras</a>'
    ext = f'<a class="out-link" href="{escape(s["website"])}">Sitio de la emisora</a>'
    if s['source'] != s['website']:
        ext += f'<a class="out-link" href="{escape(s["source"])}">Fuente del catálogo</a>'
    content = f'''{breadcrumb}<article class="detail">
<div class="detail-top">{logo(s, 96, False)}<div><p class="kicker">{escape(freq)} · {escape(loc)}</p><h1>{escape(name)}</h1></div></div>
<p class="intro">{escape(intro)}</p>
<div class="detail-actions">{play}{ext}</div>
<dl class="facts">{facts}</dl></article>'''
    if related:
        content += '<section class="catalog" aria-labelledby="related"><h2 id="related">Más radios de la zona</h2>' + cards(related) + '</section>'
    radio = schema('RadioStation', name=name, url=ORIGIN + href, description=desc)
    if not international:
        radio['address'] = {'@type': 'PostalAddress', 'addressLocality': s['city'],
                            'addressRegion': department_name(s['department']), 'addressCountry': 'PY'}
    if s['logo']:
        radio['logo'] = s['logo']
        radio['image'] = s['logo']
    return page(title, desc, href, content, (radio, breadcrumb_schema), image=s['logo'] or SOCIAL, index=listed)


def write(root, path, data):
    target = root / path.lstrip('/')
    if path.endswith('/'):
        target /= 'index.html'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(data, encoding='utf-8')


def render(root, catalog, raw):
    all_stations = sorted(validate(catalog), key=lambda s: (slug(s['name']), s['id']))
    stations = [s for s in all_stations if is_listed(s)]
    groups = defaultdict(list)
    for s in stations:
        if s['department'] != 'Sin confirmar':
            groups[s['department']].append(s)
    groups = dict(sorted(groups.items(), key=lambda item: slug(item[0])))
    paths = ['/', '/departamentos/']
    hero = f'''<section class="hero" aria-labelledby="hero-title">
<picture aria-hidden="true"><source media="(max-width: 650px)" srcset="/assets/estudio-movil.webp"><img width="1500" height="1000" alt="" src="/assets/estudio.webp" fetchpriority="high"></picture>
<div class="hero-content"><p class="kicker"><span aria-hidden="true"></span> RADIO EN VIVO</p>
<h1 id="hero-title">Radios de Paraguay</h1>
<p>Escuchá emisoras AM y FM de todo el país. Encontrá tu radio por nombre, ciudad o frecuencia.</p>
<a href="#catalogo" class="listen">Explorar emisoras</a></div></section>'''
    home_schema = schema('WebSite', name=BRAND, url=ORIGIN + '/', alternateName='Radios PY', inLanguage='es-PY', description=DESCRIPTION)
    write(root, '/', page('Radios de Paraguay en vivo', DESCRIPTION, '/',
                          hero + directory(stations, groups) + '<section class="catalog" aria-labelledby="regions"><h2 id="regions">Radios por departamento</h2>' + department_cards(groups) + '</section>', (home_schema,), hero=True))
    dept_title = 'Radios por departamento'
    dept_desc = 'Explorá radios AM y FM en vivo de Paraguay por departamento y encontrá emisoras de tu ciudad.'
    trail, breadcrumb = crumbs([('Inicio', '/'), ('Departamentos', '/departamentos/')])
    write(root, '/departamentos/', page(dept_title + ' | ' + BRAND, dept_desc, '/departamentos/',
          f'{trail}<div class="subhead"><h1>{dept_title}</h1><p>{dept_desc}</p></div>{department_cards(groups)}',
          (schema('CollectionPage', name=dept_title, url=ORIGIN + '/departamentos/'), breadcrumb)))
    for dep, items in groups.items():
        path = department_url(dep)
        paths.append(path)
        if dep == 'Mundo':
            title = 'Radios internacionales en vivo'
            desc = f'Escuchá {len(items)} emisoras internacionales en vivo. Buscá por ciudad, nombre o frecuencia.'
        else:
            area = 'Asunción' if dep == 'Capital' else dep
            title = f'Radios de {area} en vivo'
            desc = f'Escuchá {len(items)} emisoras AM y FM de {area}, Paraguay. Buscá por ciudad, nombre o frecuencia.'
        cities = sorted({station['city'] for station in items}, key=slug)
        city_summary = ''
        if len(cities) > 1:
            city_summary = f'<p>Ciudades del catálogo: {escape(", ".join(cities))}.</p>'
        trail, breadcrumb = crumbs([('Inicio', '/'), ('Departamentos', '/departamentos/'), (department_name(dep), path)])
        write(root, path, page(f'{title} | {BRAND}', desc, path,
              f'{trail}<div class="subhead"><h1>{escape(title)}</h1><p>{escape(desc)}</p>{city_summary}</div>{directory(items, department=dep)}',
              (schema('CollectionPage', name=title, url=ORIGIN + path), breadcrumb)))
    for s in all_stations:
        path = station_url(s)
        if is_listed(s):
            paths.append(path)
        group = groups.get(s['department'], [])
        related = sorted((r for r in group if r != s), key=lambda r: r['city'] != s['city'])[:6]
        write(root, path, station_page(s, group, related))
    urls = ''.join(f'<url><loc>{escape(ORIGIN + path)}</loc></url>' for path in paths)
    write(root, '/sitemap.xml', '<?xml version="1.0" encoding="UTF-8"?>\n'
          '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + urls + '</urlset>\n')
    write(root, '/robots.txt', f'User-agent: *\nAllow: /\nDisallow: /api/\nSitemap: {ORIGIN}/sitemap.xml\n')
    write(root, '/404.html', page('Página no encontrada | ' + BRAND, 'La página solicitada no existe.', '/404.html',
          '<section class="subhead"><h1>Página no encontrada</h1><p>Buscá la emisora en el catálogo.</p><a class="listen" href="/#catalogo">Ir a las emisoras</a></section>', index=False))
    (root / 'catalog.json').write_bytes(raw)
    shutil.copytree(ROOT / 'assets', root / 'assets')


def build(publish, local_catalog):
    if local_catalog:
        raw = local_catalog.read_bytes()
    else:
        with urlopen(Request(CATALOG, headers={'User-Agent': BRAND}), timeout=20) as response:
            raw = response.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError('El catálogo supera el tamaño permitido')
    catalog = json.loads(raw)
    validate(catalog)
    digest = hashlib.sha256(raw + Path(__file__).read_bytes())
    for asset in sorted((ROOT / 'assets').iterdir()):
        digest.update(asset.name.encode())
        digest.update(asset.read_bytes())
    name = digest.hexdigest()[:20]
    publish.mkdir(parents=True, exist_ok=True)
    releases = publish / 'releases'
    releases.mkdir(exist_ok=True)
    current = publish / 'current'
    target = releases / name
    if current.is_symlink() and current.resolve() == target.resolve():
        print(f'Sin cambios · {len(catalog["stations"])} emisoras')
        return
    if not target.exists():
        with TemporaryDirectory(dir=releases) as temporary:
            rendered = Path(temporary) / 'site'
            rendered.mkdir()
            render(rendered, catalog, raw)
            rendered.rename(target)
    temporary_link = publish / f'.current-{os.getpid()}'
    temporary_link.symlink_to(Path('releases') / name)
    os.replace(temporary_link, current)
    old_releases = sorted((p for p in releases.iterdir() if re.fullmatch(r'[a-f0-9]{20}', p.name) and p != target),
                          key=lambda p: p.stat().st_mtime, reverse=True)
    for obsolete in old_releases[2:]:
        shutil.rmtree(obsolete)
    print(f'Publicado {name} · {len(catalog["stations"])} emisoras')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--publish', type=Path, required=True)
    parser.add_argument('--catalog', type=Path)
    args = parser.parse_args()
    build(args.publish, args.catalog)
