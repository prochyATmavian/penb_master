#!/bin/bash
# OpenAI sign-in for the private PENB operator. Credentials stay in the service user's home.
set -euo pipefail
cd "$(dirname "$0")/.."
host=${PENB_EINFRA_HOST:-}
if [ -z "$host" ] && [ -f runtime/einfra-host ]; then
    host=$(cat runtime/einfra-host)
fi
case "$host" in
    ''|*[!0-9A-Za-z.-]*|-*) echo "Zadejte adresu serveru do runtime/einfra-host." >&2; exit 1 ;;
esac
key="$HOME/.ssh/penb_master_einfra"
echo 'Přihlašujete svůj osobní Codex na server PENB master pro zpracování projektů podle nastavení přístupu v portálu.'
echo 'Ponechte toto okno otevřené. V prohlížeči potvrďte přihlášení na stránce OpenAI.'
ssh -T -a -x -o ConnectTimeout=10 -o IdentitiesOnly=yes -o BatchMode=yes \
    -o ExitOnForwardFailure=yes -L 127.0.0.1:1455:127.0.0.1:1455 \
    -o StrictHostKeyChecking=yes -o UserKnownHostsFile="${key}_known_hosts" -i "$key" "ubuntu@$host" \
    'sudo -u penb-codex -H /opt/penb/codex-0.177.4/codex login' 2>&1 | python3 -u -c '
import re
import subprocess
import sys
from urllib.parse import urlsplit
opened = False
for line in sys.stdin:
    print(line.rstrip(), flush=True)
    for address in re.findall(r"https://[^\s\x1b]+", line):
        url = urlsplit(address)
        if not opened and url.hostname == "auth.openai.com" and url.path == "/oauth/authorize":
            opened = subprocess.run(["open", address]).returncode == 0
'
