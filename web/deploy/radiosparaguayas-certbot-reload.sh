#!/bin/sh
# Reload only when Certbot renews this site's certificate.
case " ${RENEWED_DOMAINS:-} " in
  *" radiosparaguayas.rojasmosqueira.com "*)
    /usr/sbin/apache2ctl configtest && /usr/bin/systemctl reload apache2
    ;;
esac
