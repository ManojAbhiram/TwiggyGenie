#!/bin/bash
# First boot of a new Ubuntu 24.04 VM. Never put secrets in instance metadata.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
release=cc9e4f1256b5c7ae4c26333b6d8d41aa5054a06f
digest=cd363fafbc60d97f48eb9db8e0936a96c80f43c1af794662cc9efd6226b8195d
root=/opt/twiggygenie

retry() {
    local delay
    for delay in 10 30 60; do
        "$@" && return 0
        sleep "$delay"
    done
    "$@"
}

# The AMD Micro has only 1 GB of RAM. Allow headroom for the UI image build.
if [[ $(awk '/MemTotal/ {print $2}' /proc/meminfo) -lt 3000000 ]]; then
    if [[ ! -f /twiggy.swap ]]; then
        (umask 077; fallocate -l 4G /twiggy.swap)
        mkswap /twiggy.swap
    fi
    grep -q '^/twiggy.swap ' /proc/swaps || swapon /twiggy.swap
    grep -q '^/twiggy.swap ' /etc/fstab || echo '/twiggy.swap none swap sw 0 0' >> /etc/fstab
fi

apt=(apt-get -o DPkg::Lock::Timeout=300 -o Acquire::Retries=4)
retry "${apt[@]}" update
retry "${apt[@]}" install -y ca-certificates curl openssl python3-venv iptables nginx docker.io docker-buildx docker-compose-v2
systemctl enable --now docker
install -d -m 0700 "$root"
cd "$root"

# The OCI public IP is mapped to the VNIC outside the guest.
ip=$(curl -4fsS --max-time 12 --retry 3 https://checkip.amazonaws.com/ ||
     curl -4fsS --max-time 12 --retry 3 https://api.ipify.org)
python3 -c 'import ipaddress, sys; assert ipaddress.IPv4Address(sys.argv[1]).is_global' "$ip"

if [[ ! -e .env ]]; then
    (
        umask 077
        {
            echo "PUBLIC_URL=https://$ip"
            echo 'APP_ENV=production'
            echo 'AI_DEFAULT_PROVIDER=builtin'
            echo "POSTGRES_PASSWORD=$(openssl rand -hex 32)"
            echo "AI_ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')"
        } > .env.new
        mv .env.new .env
    )
fi
host=$(sed -n 's|^PUBLIC_URL=https://||p' .env)
if [[ "$host" != "$ip" ]]; then
    # Preserve the domain, redirects and renewal configuration from domain.sh.
    if ! grep -Fxq "    server_name $host;" "$root/tls.conf" ||
       [[ $(getent ahostsv4 "$host" | awk '{print $1}' | sort -u) != "$ip" ]]; then
        echo "Review PUBLIC_URL and DNS before updating this host."
        exit 1
    fi
fi

# Add two host rules without flushing OCI's existing storage and metadata protections.
cat >/etc/systemd/system/twiggy-web.service <<'UNIT'
[Unit]
Description=Allow inbound HTTP and HTTPS on the Twiggy Genie host
After=network.target netfilter-persistent.service

[Service]
Type=oneshot
ExecStart=/bin/sh -ec 'iptables -C INPUT -p tcp -m multiport --dports 80,443 -j ACCEPT 2>/dev/null || iptables -I INPUT 1 -p tcp -m multiport --dports 80,443 -j ACCEPT'
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now twiggy-web.service
if [[ "$host" == "$ip" ]]; then
    install -d -m 0755 /var/www/acme
    cat > /etc/nginx/sites-available/twiggy <<'HTTP'
server {
    listen 80 default_server;
    server_name __IP__;
    access_log off;
    location ^~ /.well-known/acme-challenge/ { root /var/www/acme; }
    location / { return 308 https://__IP__$request_uri; }
}
HTTP
    sed -i "s/__IP__/$ip/g" /etc/nginx/sites-available/twiggy
    ln -sfn /etc/nginx/sites-available/twiggy /etc/nginx/sites-enabled/default
    nginx -t
    systemctl enable --now nginx
    systemctl reload nginx

    # Obtain a trusted certificate directly for the IPv4 address. Renew every few days.
    python3 -m venv "$root/acme"
    retry "$root/acme/bin/pip" install --disable-pip-version-check 'certbot>=5.4,<7'
    cat > "$root/tls.conf" <<'HTTPS'
server {
    listen 443 ssl default_server;
    server_name __IP__;
    ssl_certificate /etc/letsencrypt/live/__IP__/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/__IP__/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    access_log off;
    server_tokens off;
    client_max_body_size 64k;
    if ($host != __IP__) { return 444; }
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
HTTPS
    sed -i "s/__IP__/$ip/g" "$root/tls.conf"
    cat > /etc/systemd/system/twiggy-cert.service <<UNIT
[Unit]
Description=Issue or renew the public IP certificate for Twiggy Genie
After=network-online.target nginx.service
Wants=network-online.target nginx.service

[Service]
Type=oneshot
ExecStart=$root/acme/bin/certbot certonly --non-interactive --agree-tos --register-unsafely-without-email --webroot -w /var/www/acme --preferred-profile shortlived --ip-address $ip --cert-name $ip --keep-until-expiring
ExecStartPost=/usr/bin/install -m 0644 $root/tls.conf /etc/nginx/sites-enabled/twiggy-tls
ExecStartPost=/usr/sbin/nginx -t
ExecStartPost=/usr/bin/systemctl reload nginx
UNIT
    cat > /etc/systemd/system/twiggy-cert.timer <<'UNIT'
[Unit]
Description=Check Twiggy Genie certificates for renewal every six hours

[Timer]
OnCalendar=*-*-* 00,06,12,18:00:00
RandomizedDelaySec=900
Persistent=true

[Install]
WantedBy=timers.target
UNIT
    systemctl daemon-reload
    systemctl enable --now twiggy-cert.timer
    systemctl start --no-block twiggy-cert.service
fi

if [[ ! -d "src-$release" ]]; then
    curl -fsSL --retry 5 --max-time 180 -o source.tar.gz \
      "https://codeload.github.com/ManojAbhiram/TwiggyGenie/tar.gz/$release"
    echo "$digest  source.tar.gz" | sha256sum -c -
    unpack=$(mktemp -d "$root/unpack.XXXXXXXX")
    tar --strip-components=1 -xzf source.tar.gz -C "$unpack"
    mv "$unpack" "src-$release"
fi
ln -sfn "src-$release" src
# Keep PostgreSQL and the app's loopback binding from the release compose.yaml.
ln -sfn ../.env src/.env
cat > src/compose.override.yaml <<'YAML'
services:
  db:
    restart: unless-stopped
    healthcheck:
      test: ["CMD", "pg_isready", "-h", "127.0.0.1", "-U", "twiggy", "-d", "twiggy"]
    logging:
      driver: local
  app:
    restart: unless-stopped
    environment:
      FORWARDED_ALLOW_IPS: "172.28.90.1"
    logging:
      driver: local
networks:
  default:
    ipam:
      config:
        - subnet: 172.28.90.0/24
          gateway: 172.28.90.1
YAML
cd src
export COMPOSE_PROJECT_NAME=twiggygenie
export COMPOSE_PARALLEL_LIMIT=1
retry docker compose up -d --build --wait --wait-timeout 300
curl -fsS --retry 5 --retry-connrefused http://127.0.0.1:8077/healthz
if ! curl -fsS --connect-to "$host:443:127.0.0.1:443" "https://$host/healthz"; then
    systemctl start twiggy-cert.service
    curl -fsS --retry 6 --retry-connrefused --connect-to "$host:443:127.0.0.1:443" "https://$host/healthz"
fi
echo "Twiggy Genie started on https://$host"
