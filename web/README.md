# Radios Paraguayas

[Web pública](https://radiosdeparaguay.rojasmosqueira.com/) del catálogo de Radios PY. Las páginas HTML del catálogo, los departamentos y las emisoras se generan a partir del mismo JSON versión 1 que usa la aplicación.

## Generar y probar

Desde la raíz del repositorio:

```sh
python3 web/build.py --catalog catalog.json --publish /tmp/radiosparaguayas
python3 -m http.server --directory /tmp/radiosparaguayas/current 8080
python3 web/resolve.py --catalog /tmp/radiosparaguayas/current/catalog.json
```

El servidor estático local sirve las páginas publicadas. En producción, el navegador consulta `/api/catalogo` una vez al abrir o recargar el directorio. El servicio consulta el catálogo oficial como máximo una vez cada 30 segundos y conserva la última copia válida. Apache sirve las fichas nuevas en su URL canónica `/emisoras/<id>/` mediante el resolver hasta la siguiente publicación. Las antiguas URL públicas `/api/ficha/<id>` redirigen a esa misma ficha. Apache dirige `/api/` al resolver en `127.0.0.1:18771`. El directorio aplica el mismo filtro que «Todas» de la app y excluye las emisoras marcadas como `unavailable`. Las emisoras vuelven a mostrarse al recuperarse según el servicio de catálogo. Las fichas publicadas con señal no disponible conservan su URL con `noindex` y quedan fuera del sitemap hasta la siguiente publicación con señal disponible. El resolver entrega direcciones de audio y renueva los enlaces temporales de los proveedores compatibles. El navegador descarga el audio directamente de cada emisora.

## Producción

Apache usa los sitios virtuales de `deploy/` para el subdominio principal. El certificado de Let's Encrypt se renueva por webroot con `/var/www/radiosparaguayas-acme`. El hook de despliegue recarga Apache tras renovar ese certificado.

El código y los recursos se instalan en `/opt/radiosparaguayas`. El temporizador `radiosparaguayas-refresh.timer` genera una publicación cada cinco minutos si cambió el catálogo en la rama principal o el código instalado. Las publicaciones quedan en `/var/www/radiosparaguayas/releases` y `current` apunta a la activa. Si la descarga o validación falla, el sitio sigue sirviendo la publicación anterior.

Después de instalar cambios en el generador o los recursos, ejecutar `sudo systemctl start radiosparaguayas-refresh.service`. Para cambios en el resolver, instalar la unidad actualizada en `/etc/systemd/system/` y ejecutar `sudo systemctl daemon-reload` seguido de `sudo systemctl restart radiosparaguayas-resolver.service`. Antes de recargar Apache por un cambio de configuración, ejecutar `sudo apache2ctl configtest`.
