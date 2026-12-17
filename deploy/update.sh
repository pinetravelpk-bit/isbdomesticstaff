#!/usr/bin/env bash
# Pull the latest site from GitHub and refresh nginx (run as root on the VPS).
set -euo pipefail
WEBROOT=/var/www/isbdomesticstaff
DOMAIN=isbdomesticstaff.pk
# files are owned by www-data; let root's git work in this folder
git config --global --get-all safe.directory | grep -qx "$WEBROOT" || git config --global --add safe.directory "$WEBROOT"
# wait while the admin panel is saving, then move to the GitHub version
# (anything the admin panel saves is already on GitHub, so nothing is lost)
exec 9>"$WEBROOT/.git/isb-admin.lock"
flock -w 300 9
git -C "$WEBROOT" fetch -q origin main
if git -C "$WEBROOT" merge-base --is-ancestor HEAD origin/main; then
  git -C "$WEBROOT" reset -q --hard origin/main
else
  echo "This copy has changes that are not on GitHub yet; keeping them."
fi
chown -R www-data:www-data "$WEBROOT"
# keep nginx config in sync, but never overwrite certbot's HTTPS edits
CONF="/etc/nginx/sites-available/$DOMAIN"
if ! grep -q "listen 443" "$CONF" 2>/dev/null; then
  cp "$WEBROOT/deploy/nginx-isbdomesticstaff.conf" "$CONF"
fi
# admin panel installed: keep its nginx snippet current and included
if [ -f /etc/nginx/snippets/isb-admin.conf ]; then
  cp "$WEBROOT/deploy/nginx-isb-admin.conf" /etc/nginx/snippets/isb-admin.conf
  sed -i '/location \^~ \/admin\/ { deny all; }/d' "$CONF"
  grep -q "snippets/isb-admin.conf" "$CONF" || sed -i "s#^\(\s*\)root $WEBROOT;#&\n\1include snippets/isb-admin.conf;#" "$CONF"
fi
nginx -t && systemctl reload nginx
# restart the admin panel (if installed) so it runs the newest code
systemctl is-enabled --quiet isb-admin 2>/dev/null && systemctl restart isb-admin || true
exec 9>&-
echo "Updated: $(git -C "$WEBROOT" log -1 --format='%h %s')"
