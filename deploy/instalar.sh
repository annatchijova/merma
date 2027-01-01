#!/usr/bin/env bash
# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.
#
# Corre como root en Ubuntu 24.04:  instalar.sh HOST COMMIT
# Se puede repetir para actualizar: no pisa las claves ni los datos.
set -euo pipefail
host="$1"; commit="$2"
export DEBIAN_FRONTEND=noninteractive

if ! command -v caddy >/dev/null; then
    apt-get update -q
    apt-get install -yq curl gpg git python3 unattended-upgrades
    curl -fsSL https://dl.cloudsmith.io/public/caddy/stable/gpg.key \
        | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
    curl -fsSL https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt \
        > /etc/apt/sources.list.d/caddy-stable.list
    apt-get update -q
    apt-get install -yq caddy
fi

# Ubuntu se actualiza solo; el repositorio de Caddy hay que sumarlo.
echo 'Unattended-Upgrade::Origins-Pattern { "origin=cloudsmith/caddy/stable"; };' \
    > /etc/apt/apt.conf.d/51merma-caddy

id merma >/dev/null 2>&1 || useradd --system --home /nonexistent --shell /usr/sbin/nologin merma
[ -d /opt/merma/.git ] || git clone -q https://github.com/annatchijova/merma.git /opt/merma
git -C /opt/merma fetch -q origin
git -C /opt/merma checkout -q --detach "$commit"

install -d -m 750 -o root -g merma /etc/merma
install -d -m 700 -o merma -g merma /var/lib/merma
umask 077
[ -s /etc/merma/hmac.key ] || head -c 32 /dev/urandom > /etc/merma/hmac.key
chown root:merma /etc/merma/hmac.key; chmod 440 /etc/merma/hmac.key
if [ ! -s /etc/merma/env ]; then
    cat > /etc/merma/env <<EOF
MERMA_OWNER_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
MERMA_HMAC_KEY_FILE=/etc/merma/hmac.key
MERMA_BASE_URL=https://$host
MERMA_TRUST_PROXY=1
EOF
fi
umask 022

cat > /usr/local/sbin/merma-instantanea <<'EOF'
#!/bin/sh
exec /usr/bin/python3 /opt/merma/deploy/instantanea.py /var/lib/merma /etc/merma/hmac.key
EOF
chmod 755 /usr/local/sbin/merma-instantanea

sed "s/{\$MERMA_HOST}/$host/" /opt/merma/deploy/Caddyfile > /etc/caddy/Caddyfile
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null
install -m 644 /opt/merma/deploy/merma.service /opt/merma/deploy/merma-ancla.service \
    /opt/merma/deploy/merma-ancla.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable -q merma merma-ancla.timer caddy
systemctl restart merma merma-ancla.timer caddy
echo "Instalado $(git -C /opt/merma rev-parse --short HEAD) en https://$host"
