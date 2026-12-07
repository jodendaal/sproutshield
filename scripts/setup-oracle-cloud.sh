#!/usr/bin/env bash
# One-command setup for SproutShield on an Ubuntu server (Oracle Cloud, etc.).
# Run as a normal user with passwordless sudo.
set -euo pipefail

REPO_URL="https://github.com/sproutshield/sproutshield.git"
INSTALL_DIR="$HOME/sproutshield"

echo "==> Updating packages"
sudo apt-get update
sudo apt-get install -y apt-transport-https ca-certificates curl gnupg lsb-release git

echo "==> Installing Docker"
if ! command -v docker &>/dev/null; then
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /usr/share/keyrings/docker-archive-keyring.gpg
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/docker-archive-keyring.gpg] https://download.docker.com/linux/ubuntu $(lsb_release -cs) stable" | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
    sudo apt-get update
    sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
    sudo usermod -aG docker "$USER"
    echo "Docker installed. You may need to log out and back in for group changes to take effect."
else
    echo "Docker already installed"
fi

echo "==> Cloning SproutShield"
if [[ -d "$INSTALL_DIR" ]]; then
    cd "$INSTALL_DIR"
    git pull
else
    git clone "$REPO_URL" "$INSTALL_DIR"
    cd "$INSTALL_DIR"
fi

echo "==> Creating environment file"
if [[ ! -f .env ]]; then
    cp .env.oracle-cloud.example .env
    echo "Created .env from example. Please edit it with your domain and JWT_SECRET."
else
    echo ".env already exists, leaving unchanged"
fi

echo "==> Done"
echo "Next steps:"
echo "  1. Edit $INSTALL_DIR/.env"
echo "  2. Set up Cloudflare Tunnel credentials in ~/.cloudflared (see docs/SETUP_ORACLE_CLOUD.md)"
echo "  3. Run: cd $INSTALL_DIR && docker compose -f docker-compose.oracle-cloud.yml up -d"
