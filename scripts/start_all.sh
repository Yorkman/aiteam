#!/usr/bin/env bash
# Bring the whole local AI Team stack up without sudo.
#
# Order matters: the VM's DNS must resolve before the Gateway starts (it dials
# api.deepseek.com and the WeCom WebSocket), and the published sandbox port
# must live on an address the VM can actually bind.
set -euo pipefail

RUNTIME_ROOT="${AITEAM_RUNTIME_ROOT:-/Users/yangpeng/WorkBuddy/aiteam-runtime}"
DEERFLOW_DIR="$RUNTIME_ROOT/deer-flow"
export PATH="$HOME/.local/bin:$PATH"

echo "[start] starting Colima VM"
colima start --runtime docker --cpu 4 --memory 6 --disk 40 --vm-type vz \
  --dns 114.114.114.114 --dns 223.5.5.5 --mount "$HOME/WorkBuddy:w" --save-config

echo "[start] restoring VM DNS"
colima ssh -- sudo rm -f /etc/resolv.conf
colima ssh -- sudo sh -c 'printf "nameserver 114.114.114.114\nnameserver 223.5.5.5\n" > /etc/resolv.conf'
colima ssh -- sudo systemctl restart docker

echo "[start] restoring Docker socket bridge used by the AIO sandbox"
colima ssh -- sudo rm -rf /tmp/aiteam-docker.sock
colima ssh -- sudo touch /tmp/aiteam-docker.sock
colima ssh -- sudo mount --bind /var/run/docker.sock /tmp/aiteam-docker.sock
ln -sf "$HOME/.colima/default/docker.sock" /tmp/aiteam-docker.sock

# The sandbox provider publishes its exec port on the host it advertises. Inside
# this VM "the host" is eth0, not the macOS-side host-gateway address, so both
# values are pinned to the VM's own IPv4 address.
echo "[start] syncing sandbox host address into .env"
VM_IP="$(colima ssh -- ip -4 -o addr show eth0 | awk '{print $4}' | cut -d/ -f1)"
if [ -z "$VM_IP" ]; then
  echo "[start] could not determine VM eth0 address" >&2
  exit 1
fi
echo "[start] VM eth0 = $VM_IP"
touch "$DEERFLOW_DIR/.env"
chmod 600 "$DEERFLOW_DIR/.env"
for kv in "DEER_FLOW_SANDBOX_HOST=$VM_IP" "DEER_FLOW_SANDBOX_BIND_HOST=$VM_IP"; do
  key="${kv%%=*}"
  if grep -q "^${key}=" "$DEERFLOW_DIR/.env"; then
    perl -pi -e "s|^${key}=.*|${kv}|" "$DEERFLOW_DIR/.env"
  else
    printf '%s\n' "$kv" >> "$DEERFLOW_DIR/.env"
  fi
done
grep -q '^DEER_FLOW_ALLOW_SYNTHETIC_DNS=' "$DEERFLOW_DIR/.env" \
  || printf 'DEER_FLOW_ALLOW_SYNTHETIC_DNS=1\n' >> "$DEERFLOW_DIR/.env"

echo "[start] starting DeerFlow (no rebuild)"
cd "$DEERFLOW_DIR"
bash scripts/deploy.sh start

echo "[start] waiting for /health/ready"
for _ in $(seq 1 40); do
  if curl -fsS -m 5 http://localhost:2026/health/ready >/dev/null 2>&1; then
    echo "[start] ready: http://localhost:2026"
    exit 0
  fi
  sleep 3
done
echo "[start] gateway did not become ready in time" >&2
exit 1
