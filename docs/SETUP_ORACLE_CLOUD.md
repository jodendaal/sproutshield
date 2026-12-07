# Deploy SproutShield on Oracle Cloud Always Free + Cloudflare Tunnel

This guide deploys the SproutShield backend and dashboard to an Oracle Cloud **Always Free** ARM VM and exposes it securely through Cloudflare Tunnel. No ports need to be opened on the Oracle firewall except SSH.

## What you get

* A free, always-on Ubuntu server (up to 4 ARM cores + 24 GB RAM in the Always Free tier).
* Encrypted HTTPS access from anywhere via Cloudflare.
* No router port forwarding or static IP needed.

## What you need

* An Oracle Cloud account (credit/debit card required for verification, but not charged on Always Free).
* A domain name you control.
* A free Cloudflare account.
* About 30 minutes.

---

## Step 1: Create an Oracle Cloud VM

1. Log in to the [Oracle Cloud Console](https://cloud.oracle.com/).
2. Go to **Compute** → **Instances** → **Create instance**.
3. Name it `sproutshield`.
4. Under **Placement**, make sure it is in an Always Free-eligible AD.
5. Under **Image and shape**:
   * **Image**: Canonical Ubuntu 24.04 (or 22.04) Minimal.
   * **Shape**: VM.Standard.A1.Flex (ARM). Choose **1 OCPU** and **6 GB RAM** for Always Free eligibility (or 4 OCPU / 24 GB if you have the quota).
6. Under **Networking**:
   * Create or select a VCN/subnet.
   * Make sure **Assign a public IPv4 address** is enabled.
7. Under **Add SSH keys**:
   * Generate a new key pair or upload your public key.
8. Click **Create**.

Once created, note the **Public IP address** and download the private key if you generated one.

---

## Step 2: Allow SSH in the security list

Oracle Cloud blocks inbound traffic by default. You only need SSH (port 22) because Cloudflare Tunnel is outbound.

1. Go to **Networking** → **Virtual cloud networks** → your VCN.
2. Click the subnet your VM is in, then the default security list.
3. Click **Add ingress rules**:
   * **Source CIDR**: `0.0.0.0/0` (or your home IP for extra security).
   * **Destination port range**: `22`.
   * **Protocol**: TCP.
4. Save.

---

## Step 3: SSH into the VM

```bash
chmod 600 /path/to/your-key.key
ssh -i /path/to/your-key.key ubuntu@<PUBLIC_IP>
```

---

## Step 4: Run the setup script

Inside the VM:

```bash
curl -fsSL https://raw.githubusercontent.com/sproutshield/sproutshield/main/scripts/setup-oracle-cloud.sh | bash
```

Or clone and run it manually:

```bash
git clone https://github.com/sproutshield/sproutshield.git ~/sproutshield
cd ~/sproutshield
bash scripts/setup-oracle-cloud.sh
```

The script installs Docker, clones the repo, and creates a `.env` file from the example.

**Important:** log out and back in after the script runs so your user is added to the `docker` group.

---

## Step 5: Set your secrets

Edit `~/sproutshield/.env`:

```bash
cd ~/sproutshield
nano .env
```

Set at least:

```dotenv
DOMAIN=yourdomain.com
JWT_SECRET=<a-long-random-secret>
CORS_ORIGINS=https://app.yourdomain.com
PUBLIC_API_URL=https://api.yourdomain.com
```

Generate a JWT secret:

```bash
openssl rand -hex 32
```

---

## Step 6: Create a Cloudflare Tunnel

You can do this from your own machine or the VM. Doing it from your own machine is often easier because it opens a browser for login.

### 6.1 Install cloudflared locally

Ubuntu/Debian:

```bash
sudo mkdir -p --mode=0755 /usr/share/keyrings
curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg | sudo tee /usr/share/keyrings/cloudflare-main.gpg >/dev/null
echo 'deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared jammy main' | sudo tee /etc/apt/sources.list.d/cloudflared.list
sudo apt-get update
sudo apt-get install -y cloudflared
```

macOS:

```bash
brew install cloudflared
```

### 6.2 Log in to Cloudflare

```bash
cloudflared tunnel login
```

Select the domain you want to use. This creates `~/.cloudflared/cert.pem`.

### 6.3 Create the tunnel

```bash
cloudflared tunnel create sproutshield
```

Note the **tunnel UUID** printed at the end.

### 6.4 Create the tunnel config

On the **Oracle VM**, create `~/.cloudflared/config.yml`:

```yaml
tunnel: <your-tunnel-uuid>
credentials-file: /home/ubuntu/.cloudflared/<your-tunnel-uuid>.json

ingress:
  - hostname: api.yourdomain.com
    service: http://server:8000
    originRequest:
      noTLSVerify: true

  - hostname: app.yourdomain.com
    service: http://web:3000
    originRequest:
      noTLSVerify: true

  - service: http_status:404
```

Replace `<your-tunnel-uuid>` and `yourdomain.com`.

### 6.5 Copy the credential file to the VM

From the machine where you created the tunnel:

```bash
scp -i /path/to/your-key.key ~/.cloudflared/<your-tunnel-uuid>.json ubuntu@<PUBLIC_IP>:/home/ubuntu/.cloudflared/
```

### 6.6 Add DNS records

Still from the machine with `cloudflared`:

```bash
cloudflared tunnel route dns sproutshield api.yourdomain.com
cloudflared tunnel route dns sproutshield app.yourdomain.com
```

---

## Step 7: Start SproutShield

Back on the Oracle VM:

```bash
cd ~/sproutshield
docker compose -f docker-compose.oracle-cloud.yml up -d
```

Check logs:

```bash
docker compose -f docker-compose.oracle-cloud.yml logs -f
```

---

## Step 8: Verify

1. Open `https://app.yourdomain.com` in your phone’s browser.
2. Register a parent account.
3. Create a family and generate a pairing code.
4. Install the child Android app and pair it using `https://api.yourdomain.com`.

---

## Updating later

```bash
cd ~/sproutshield
git pull
docker compose -f docker-compose.oracle-cloud.yml down
docker compose -f docker-compose.oracle-cloud.yml up -d --build
```

---

## Backups

The SQLite database lives in a Docker volume. Back it up regularly:

```bash
docker run --rm -v sproutshield-data:/data -v "$HOME/backups":/backup ubuntu \
  tar czf /backup/sproutshield-db-$(date +%F).tar.gz -C /data .
```

Store backups off the VM (e.g. S3, rsync to home).

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Cannot SSH to VM | Security list blocks port 22 | Add ingress rule for port 22 |
| `docker` command not found | Not in `docker` group | Log out and back in |
| Cloudflare Tunnel shows `404` | Ingress hostnames mismatch | Check `config.yml` and DNS records |
| Dashboard works, API login fails | Wrong `JWT_SECRET` or CORS | Verify `.env` values and restart compose |
| Child app cannot pair | Wrong `PUBLIC_API_URL` or firewall | Use the Cloudflare API hostname, check `.env` |

---

## Security notes

* Keep the Oracle SSH key private and rotate it if leaked.
* Back up `~/.cloudflared/<uuid>.json`; without it you must recreate the tunnel.
* Do not commit `.env` or Cloudflare credentials to Git.
* Consider enabling Cloudflare Access on `app.yourdomain.com` for an extra login screen (the child API must stay publicly reachable).
