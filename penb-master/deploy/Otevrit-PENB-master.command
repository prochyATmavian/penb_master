#!/bin/sh
# macOS launcher for the private PENB master test server
set -eu
cd "$(dirname "$0")/.."
host=${PENB_SSH_HOST:-}
if [ -z "$host" ] && [ -f runtime/oci-host ]; then
    host=$(cat runtime/oci-host)
fi
case "$host" in
    ''|*[!0-9A-Za-z.-]*|-*) echo "Zadejte adresu serveru do runtime/oci-host." >&2; exit 1 ;;
esac
socket="$HOME/.ssh/penb_master_%C"
server="ubuntu@$host"
key="$HOME/.ssh/penb_master_oci"
url="http://127.0.0.1:8790/"
if [ "${1:-}" = --stop ]; then
    exec ssh -S "$socket" -O exit "$server"
fi
if ! ssh -S "$socket" -O check "$server" 2>/dev/null; then
    ssh -fNT -M -S "$socket" -o ExitOnForwardFailure=yes \
        -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -o ConnectTimeout=10 \
        -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes \
        -o UserKnownHostsFile="${key}_known_hosts" -i "$key" \
        -L 127.0.0.1:8790:127.0.0.1:8788 "$server"
fi
curl --noproxy '*' -fsS --max-time 12 --retry 2 --retry-connrefused "${url}studio/projects" -o /dev/null
echo "PENB master běží na $url"
if [ "${1:-}" != --no-browser ]; then
    open "$url"
fi
