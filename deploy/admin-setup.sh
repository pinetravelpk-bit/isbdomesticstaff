#!/usr/bin/env bash
# One-time install of the admin panel at https://isbdomesticstaff.pk/admin/ (run as root on the VPS).
#   bash /var/www/isbdomesticstaff/deploy/admin-setup.sh
# Safe to re-run. Run it again after adding the GitHub key it prints.
set -euo pipefail

DOMAIN="isbdomesticstaff.pk"
WEBROOT="/var/www/isbdomesticstaff"
DATA="/var/lib/isb-admin"
KEY="$DATA/deploy_key"
REMOTE="git@github.com:pinetravelpk-bit/isbdomesticstaff.git"
SITE_CONF="/etc/nginx/sites-available/$DOMAIN"

[ "$(id -u)" = 0 ] || { echo "Run this as root."; exit 1; }
[ -d "$WEBROOT/.git" ] || { echo "!! $WEBROOT is not a git copy of the site. Run deploy/setup.sh first."; exit 1; }

echo "==> Getting the latest site files"
git config --global --get-all safe.directory | grep -qx "$WEBROOT" || git config --global --add safe.directory "$WEBROOT"
bash "$WEBROOT/deploy/update.sh" >/dev/null || true

echo "==> Installing packages"
apt-get update -y >/dev/null
apt-get install -y python3-flask gunicorn git >/dev/null

echo "==> GitHub key for saving changes"
mkdir -p "$DATA"
if [ ! -f "$KEY" ]; then
  ssh-keygen -q -t ed25519 -N "" -C "isbdomesticstaff-admin" -f "$KEY"
fi
ssh-keyscan -t ed25519 github.com > "$DATA/known_hosts" 2>/dev/null
chown -R www-data:www-data "$DATA" "$WEBROOT"
chmod 700 "$DATA"; chmod 600 "$KEY"

GIT_SSH="ssh -i $KEY -o IdentitiesOnly=yes -o UserKnownHostsFile=$DATA/known_hosts -o BatchMode=yes"
if ! sudo -u www-data env GIT_SSH_COMMAND="$GIT_SSH" git -C "$WEBROOT" push --dry-run "$REMOTE" HEAD:refs/heads/admin-key-test >/dev/null 2>&1; then
  echo
  echo "!! One step on GitHub is needed. Open:"
  echo "   https://github.com/pinetravelpk-bit/isbdomesticstaff/settings/keys/new"
  echo "   Title: admin panel   Key: copy the line below   Tick: Allow write access   -> Add key"
  echo
  cat "$KEY.pub"
  echo
  echo "Then run this script again:  bash $WEBROOT/deploy/admin-setup.sh"
  exit 1
fi
echo "   GitHub key works."

echo "==> Admin login"
NEW_PASSWORD=""
# an earlier run that did not finish: start the login fresh so the new password is shown
[ -f "$DATA/.installed" ] || rm -f "$DATA/config.json"
if [ ! -f "$DATA/config.json" ]; then
  # no typing needed: make a password and show it at the end (change it later in the panel)
  if [ -z "${ISB_ADMIN_PASSWORD:-}" ]; then
    NEW_PASSWORD=$(python3 -c 'import secrets; print(secrets.token_urlsafe(9))')
    export ISB_ADMIN_PASSWORD="$NEW_PASSWORD"
  fi
  python3 "$WEBROOT/admin/manage.py" init --config "$DATA/config.json" --site-root "$WEBROOT" \
    --remote "$REMOTE" --ssh-key "$KEY" --site-url "https://$DOMAIN/" --username "${ISB_ADMIN_USER:-admin}"
  unset ISB_ADMIN_PASSWORD
else
  echo "   Login already set (to change it: python3 $WEBROOT/admin/manage.py passwd --config $DATA/config.json)"
fi
chown www-data:www-data "$DATA/config.json"; chmod 600 "$DATA/config.json"

echo "==> Service"
cp "$WEBROOT/deploy/isb-admin.service" /etc/systemd/system/isb-admin.service
systemctl daemon-reload
systemctl enable isb-admin >/dev/null 2>&1
systemctl restart isb-admin
sleep 2
systemctl is-active --quiet isb-admin || { journalctl -u isb-admin -n 30 --no-pager; echo "!! Admin service did not start."; exit 1; }

echo "==> nginx"
mkdir -p /etc/nginx/snippets
cp "$WEBROOT/deploy/nginx-isb-admin.conf" /etc/nginx/snippets/isb-admin.conf
cp "$SITE_CONF" "$DATA/nginx-site.backup"
# the snippet replaces the "deny /admin/" line; add it to every server block that serves the site
sed -i '/location \^~ \/admin\/ { deny all; }/d' "$SITE_CONF"
if ! grep -q "snippets/isb-admin.conf" "$SITE_CONF"; then
  sed -i -E "s#^([[:space:]]*)root[[:space:]]+$WEBROOT/?;#&\n\1include snippets/isb-admin.conf;#" "$SITE_CONF"
fi
if ! grep -q "snippets/isb-admin.conf" "$SITE_CONF"; then
  # no matching root line: add it after every server_name line for this domain
  sed -i -E "s#^([[:space:]]*)server_name[[:space:]].*$DOMAIN.*;#&\n\1include snippets/isb-admin.conf;#" "$SITE_CONF"
fi
grep -q "snippets/isb-admin.conf" "$SITE_CONF" || { echo "!! Could not find the site block in $SITE_CONF"; grep -n "server_name\|root\|listen" "$SITE_CONF"; exit 1; }
if ! nginx -t 2>/dev/null; then
  cp "$DATA/nginx-site.backup" "$SITE_CONF"
  nginx -t; echo "!! nginx config problem, restored the old config."; exit 1
fi
systemctl reload nginx

if curl -s -o /dev/null -w '%{http_code}' -H "Host: $DOMAIN" http://127.0.0.1:8090/admin/login | grep -q 200; then
  echo
  touch "$DATA/.installed"
  echo "==> Done. Open https://$DOMAIN/admin/ and log in."
  if [ -n "$NEW_PASSWORD" ]; then
    echo
    echo "   Username: ${ISB_ADMIN_USER:-admin}"
    echo "   Password: $NEW_PASSWORD"
    echo "   (write it down; you can change it in the panel under Password)"
  fi
else
  echo "!! The admin app is running but did not answer as expected:"
  journalctl -u isb-admin -n 20 --no-pager
fi
