#!/usr/bin/env bash
# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.
#
# Corre en la PC de la dueña: baja una copia, la verifica y recién entonces la
# guarda cifrada. Si algo falla no toca las copias anteriores.
#   ~/.config/merma/respaldo.clave   frase de cifrado (guardar otra copia afuera)
#   ~/.ssh/config                    define el host "merma"
set -euo pipefail
umask 077
aqui="$(cd "$(dirname "$0")" && pwd)"
conf="${MERMA_CONF:-$HOME/.config/merma}"
destino="${MERMA_RESPALDOS:-$HOME/merma-respaldos}"
guardar="${MERMA_GUARDAR:-60}"
mkdir -p "$destino"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

ssh -o BatchMode=yes -o ConnectTimeout=20 merma sudo /usr/local/sbin/merma-instantanea > "$tmp/copia.tar"
mkdir "$tmp/abierta"
tar -xf "$tmp/copia.tar" -C "$tmp/abierta"
final="$destino/merma-$(date -u +%Y%m%dT%H%M%SZ).tar.gpg"
gpg --batch --yes --quiet --pinentry-mode loopback --passphrase-file "$conf/respaldo.clave" \
    --symmetric --cipher-algo AES256 -o "$tmp/copia.gpg" "$tmp/copia.tar"
# La copia cifrada se abre de nuevo: un respaldo que no abre no es un respaldo.
gpg --batch --quiet --pinentry-mode loopback --passphrase-file "$conf/respaldo.clave" \
    -d "$tmp/copia.gpg" | cmp - "$tmp/copia.tar"
python3 "$aqui/comprobar.py" "$tmp/abierta" "$conf/visto.json"
mv "$tmp/copia.gpg" "$final"
echo "Guardada: $final"
ls -1 "$destino"/merma-*.tar.gpg | head -n "-$guardar" | xargs -r rm --
