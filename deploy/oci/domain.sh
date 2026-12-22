#!/bin/bash
# Enable a DNS name on a running Twiggy Genie Micro without replacing PostgreSQL.
set -euo pipefail
root=/opt/twiggygenie
domain=${1:?usage: domain.sh hostname public-ipv4}
ip=${2:?supply the VM public IPv4 address}
cd "$root/src"
exec 9>"$root/domain.lock"
flock -n 9 || { echo 'A domain update is already running.'; exit 1; }
python3 - "$domain" "$ip" <<'PY'
import ipaddress, re, socket, sys
name, address = sys.argv[1:]
labels = name.split(".")
if (len(name) > 253 or len(labels) < 2 or labels[-1].isdigit()
        or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", s) for s in labels)):
    sys.exit("Use a DNS hostname without a scheme, port or path.")
addresses = {r[4][0] for r in socket.getaddrinfo(name, 443, type=socket.SOCK_STREAM)}
if not ipaddress.IPv4Address(address).is_global or addresses != {address}:
    sys.exit("DNS must resolve only to this VM's public IPv4 address.")
PY
test -s "/etc/letsencrypt/live/$ip/fullchain.pem"
test "$(readlink -f .env)" = "$root/.env"
grep -Fxq "PUBLIC_URL=https://$ip" .env || grep -Fxq "PUBLIC_URL=https://$domain" .env
compose=(docker compose -p twiggygenie)
cert="$root/acme/bin/certbot"
"$cert" certonly --non-interactive --webroot -w /var/www/acme --cert-name "$domain" \
    -d "$domain" --keep-until-expiring

backup=$(mktemp -d "$root/before-domain.XXXXXXXX")
site=/etc/nginx/sites-available/twiggy
tls=/etc/nginx/sites-enabled/twiggy-tls
unit=/etc/systemd/system/twiggy-cert.service
cp -p "$root/.env" "$root/tls.conf" "$site" "$tls" "$unit" "$backup/"
echo "Saved the previous configuration under $backup"

# Keep the old IP valid for bookmarks and existing readiness checks.
cat > "$backup/http.new" <<'NGINX'
server {
    listen 80 default_server;
    server_name __IP__ __DOMAIN__;
    access_log off;
    location ^~ /.well-known/acme-challenge/ { root /var/www/acme; }
    location / { return 308 https://__DOMAIN__$request_uri; }
}
NGINX
cat > "$backup/tls.new" <<'NGINX'
server {
    listen 443 ssl default_server;
    server_name __IP__;
    ssl_certificate /etc/letsencrypt/live/__IP__/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/__IP__/privkey.pem;
    access_log off;
    server_tokens off;
    if ($host != __IP__) { return 444; }
    location = /healthz { proxy_pass http://127.0.0.1:8077; }
    location / { return 308 https://__DOMAIN__$request_uri; }
}
server {
    listen 443 ssl;
    server_name __DOMAIN__;
    ssl_certificate /etc/letsencrypt/live/__DOMAIN__/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/__DOMAIN__/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    access_log off;
    server_tokens off;
    client_max_body_size 64k;
    if ($host != __DOMAIN__) { return 444; }
    location / {
        proxy_pass http://127.0.0.1:8077;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header Connection "";
        proxy_buffering off;
        proxy_read_timeout 180s;
    }
}
NGINX
sed -i -e "s/__IP__/$ip/g" -e "s/__DOMAIN__/$domain/g" "$backup/http.new" "$backup/tls.new"
cat > "$backup/cert.new" <<'UNIT'
[Unit]
Description=Renew both Twiggy Genie certificates and reload Nginx on renewal
After=network-online.target nginx.service
Wants=network-online.target nginx.service

[Service]
Type=oneshot
ExecStart=/opt/twiggygenie/acme/bin/certbot renew --non-interactive --deploy-hook "/usr/bin/systemctl reload nginx"
UNIT

temporary=
changed=false
restart_app() {
    "${compose[@]}" up -d --no-deps --no-build --force-recreate --wait --wait-timeout 180 app
}
finish() {
    local result=$?
    trap - EXIT
    set +e
    if (( result != 0 )); then
        echo "Restoring previous settings from $backup" >&2
        if $changed; then
            cp -p "$backup/.env" "$root/.env"
            restart_app
        fi
        cp -p "$backup/twiggy" "$site"
        cp -p "$backup/twiggy-tls" "$tls"
        cp -p "$backup/tls.conf" "$root/tls.conf"
        cp -p "$backup/twiggy-cert.service" "$unit"
        systemctl daemon-reload
        nginx -t && systemctl reload nginx
    fi
    if [[ -n $temporary ]]; then docker stop -t 20 "$temporary" >/dev/null; fi
    exit "$result"
}
trap finish EXIT

# Serve the same image on loopback during the single app container's restart.
temporary=$("${compose[@]}" run -d -T --rm --no-deps --pull never -p 127.0.0.1:8078:8077 \
    -e "PUBLIC_URL=https://$domain" app python -m app)
curl -fsS --retry 20 --retry-delay 3 --retry-all-errors -H "Host: $domain" \
    http://127.0.0.1:8078/healthz
install -m 0644 "$backup/cert.new" "$unit"
systemctl daemon-reload
systemctl enable --now twiggy-cert.timer
install -m 0644 "$backup/http.new" "$site"
sed 's/127\.0\.0\.1:8077/127.0.0.1:8078/g' "$backup/tls.new" > "$tls"
nginx -t
systemctl reload nginx

check_https() {
    curl -fsS --retry 6 --retry-all-errors --retry-delay 1 \
        --resolve "$domain:443:127.0.0.1" "https://$domain/healthz" | grep -F '"status":"ok"'
}
check_https
changed=true
sed -i "s|^PUBLIC_URL=.*|PUBLIC_URL=https://$domain|" "$root/.env"
restart_app
install -m 0644 "$backup/tls.new" "$root/tls.conf"
install -m 0644 "$root/tls.conf" "$tls"
nginx -t
systemctl reload nginx
check_https
echo "Serving https://$domain"
