#!/usr/bin/env bash
# Run on a dedicated Ubuntu host after provisioning TLS and the two demo logins.
set -euo pipefail
cd /opt/dayzero
id dayzero >/dev/null 2>&1 || useradd --system --home-dir /var/lib/dayzero --shell /usr/sbin/nologin dayzero
install -d -o dayzero -g dayzero -m 700 /var/lib/dayzero
/opt/acme/bin/uv sync --frozen --no-dev --extra orders
chmod -R a+rX /opt/dayzero
install -m 644 deploy/dayzero.service /etc/systemd/system/dayzero.service
if [[ ! -e /var/lib/dayzero/procurement/audit.json ]]; then
    sudo -u dayzero .venv/bin/python -B -m dayzero.cli --seed 42 --output /var/lib/dayzero/procurement
fi
systemctl daemon-reload
systemctl enable dayzero.service
systemctl restart dayzero.service
nginx -t
systemctl reload nginx
