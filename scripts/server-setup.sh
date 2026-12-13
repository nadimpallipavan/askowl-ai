#!/usr/bin/env bash
# One-time setup on a fresh Ubuntu/Debian VPS (e.g. Hostinger KVM). Run as root:
#   bash scripts/server-setup.sh askowl.yourdomain.com
# Safe to run again: it never overwrites existing passwords or data.
set -euo pipefail

DOMAIN="${1:-}"
if [[ -z "$DOMAIN" || "$DOMAIN" == http* ]]; then
  echo "Usage: bash scripts/server-setup.sh your.domain.com   (no https://)"
  exit 1
fi
cd "$(dirname "$0")/.."
APP_DIR="$(pwd)"

echo "==> 1/6 Installing Docker (if needed)"
if ! command -v docker >/dev/null 2>&1; then
  apt-get update -y
  apt-get install -y ca-certificates curl
  curl -fsSL https://get.docker.com | sh
fi
docker compose version >/dev/null

echo "==> 2/6 Firewall: allow SSH, HTTP, HTTPS only"
if command -v ufw >/dev/null 2>&1; then
  ufw allow OpenSSH >/dev/null
  ufw allow 80/tcp >/dev/null
  ufw allow 443/tcp >/dev/null
  ufw --force enable >/dev/null
fi

echo "==> 3/6 Creating deploy/.env (keeps existing values)"
if [[ ! -f deploy/.env ]]; then
  cp deploy/env.production.example deploy/.env
  sed -i "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 24)|" deploy/.env
  sed -i "s|^SECRET_KEY=.*|SECRET_KEY=$(openssl rand -hex 48)|" deploy/.env
fi
sed -i "s|^DOMAIN=.*|DOMAIN=${DOMAIN}|" deploy/.env
chmod 600 deploy/.env

echo "==> 4/6 Checking DNS for ${DOMAIN}"
SERVER_IP="$(curl -fsS --max-time 5 https://api.ipify.org 2>/dev/null || true)"
# Ask public DNS (not /etc/hosts, which maps the server's own hostname to 127.0.1.1)
DNS_IP="$(curl -fsS --max-time 5 "https://dns.google/resolve?name=${DOMAIN}&type=A" 2>/dev/null | grep -o '"data":"[0-9.]*"' | head -1 | cut -d'"' -f4 || true)"
if [[ -n "$SERVER_IP" && "$DNS_IP" != "$SERVER_IP" ]]; then
  echo "   WARNING: ${DOMAIN} points to '${DNS_IP:-nothing}', this server is ${SERVER_IP}."
  echo "   Add a DNS A record (${DOMAIN} -> ${SERVER_IP}) in Hostinger; HTTPS starts once it matches."
fi

echo "==> Checking that ports 80/443 are free for HTTPS"
command -v ss >/dev/null 2>&1 || apt-get install -y iproute2 >/dev/null
BUSY="$(ss -Htlnp '( sport = :80 or sport = :443 )' 2>/dev/null | grep -v docker-proxy || true)"
if [[ -n "$BUSY" ]]; then
  echo "   ERROR: another program already uses port 80 or 443 on this VPS:"
  echo "$BUSY" | sed 's/^/     /'
  echo "   Stop it (e.g. 'systemctl disable --now nginx' or 'apache2'), or ask for help, then re-run."
  exit 1
fi

echo "==> 5/6 Building and starting AskOwl (first build takes a few minutes)"
docker compose -f docker-compose.prod.yml --env-file deploy/.env up -d --build

echo "==> 6/6 Daily database backup at 03:00 (keeps 14 days in ${APP_DIR}/backups)"
chmod +x scripts/backup.sh scripts/update.sh
( crontab -l 2>/dev/null | grep -v "askowl-backup" ; echo "0 3 * * * ${APP_DIR}/scripts/backup.sh >> /var/log/askowl-backup.log 2>&1 # askowl-backup" ) | crontab -

echo
echo "Done. Open https://${DOMAIN} and click 'Create account'."
echo "Add your Anthropic key:  nano deploy/.env   then:  bash scripts/update.sh"
