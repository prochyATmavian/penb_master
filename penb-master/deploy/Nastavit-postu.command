#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
server=${PENB_EINFRA_HOST:-}
if [ -z "$server" ] && [ -f runtime/einfra-host ]; then
    server=$(cat runtime/einfra-host)
fi
case "$server" in
    ''|*[!0-9A-Za-z.-]*|-*) echo 'Chybí platná adresa serveru v runtime/einfra-host.' >&2; exit 1 ;;
esac
key="$HOME/.ssh/penb_master_einfra"
echo 'Po ověření SMTP se začnou odesílat i čekající zprávy o schválení registrace.'
ssh -t -a -x -o ConnectTimeout=10 -o IdentitiesOnly=yes -o BatchMode=yes \
    -o StrictHostKeyChecking=yes -o UserKnownHostsFile="${key}_known_hosts" -i "$key" "ubuntu@$server" \
    'sudo /usr/bin/python3 -IB /opt/penb/current/deploy/configure_mail.py'
