#!/usr/bin/env bash
set -euo pipefail

# SproutShield Proxmox LXC bootstrap
# Run this script inside a privileged Debian 12 LXC container.

export DEBIAN_FRONTEND=noninteractive

echo "=== Installing dependencies ==="
apt-get update
apt-get install -y ca-certificates curl gnupg lsb-release git jq nginx

echo "=== Installing Docker ==="
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $(. /etc/os-release && echo "$VERSION_CODENAME") stable" > /etc/apt/sources.list.d/docker.list
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker

echo "=== Cloning SproutShield ==="
mkdir -p /opt
cd /opt
if [ ! -d sproutshield ]; then
  git clone https://github.com/sproutshield/sproutshield.git
fi
cd sproutshield
git pull

echo "=== Configuring environment ==="
IP=$(hostname -I | awk '{print $1}')
JWT_SECRET=$(openssl rand -hex 32)

cat > docker-compose.override.yml <<EOF
services:
  server:
    network_mode: host
    environment:
      - JWT_SECRET=${JWT_SECRET}
      - CORS_ORIGINS=http://${IP},http://${IP}:3000
      - LLM_ENABLED=false
      - LLM_BASE_URL=http://localhost:4000
      - LLM_MODEL=ollama/qwen2.5:3b
      - LLM_API_KEY=
  web:
    network_mode: host
    build:
      args:
        - NEXT_PUBLIC_API_URL=/api
    environment:
      - NEXT_PUBLIC_API_URL=/api
      - API_URL=http://localhost:8000
EOF
chmod 600 docker-compose.override.yml

echo "=== Starting SproutShield ==="
docker compose -f docker-compose.yml -f docker-compose.proxy.yml up --build -d

echo "=== Installing Nginx reverse proxy ==="
cat > /etc/nginx/sites-available/sproutshield <<'NGINX'
server {
    listen 80;
    server_name _;

    location /api/ {
        proxy_pass http://localhost:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location / {
        proxy_pass http://localhost:3000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
    }
}
NGINX

rm -f /etc/nginx/sites-enabled/default
ln -sf /etc/nginx/sites-available/sproutshield /etc/nginx/sites-enabled/sproutshield
nginx -t
systemctl enable --now nginx

echo "=== Waiting for services ==="
sleep 15

echo "=== Health checks ==="
curl -sf http://localhost:8000/health && echo " API OK"
curl -sf http://localhost/ >/dev/null && echo " Dashboard OK"

echo ""
echo "=== SproutShield deployed on Proxmox LXC ==="
echo "Container IP: ${IP}"
echo "Dashboard:    http://${IP}/"
echo "API docs:     http://${IP}/api/docs"
echo ""
echo "Next steps:"
echo "1. Open http://${IP}/register"
echo "2. Create a parent account"
echo "3. Create a family and pair a child device"
