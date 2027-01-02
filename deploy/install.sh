#!/bin/bash
# Run once by the owner from a clean checkout of main, after reading it:
#   sudo bash deploy/install.sh /path/to/pilot.pem
# Safe to run again. It enables nothing and leaves the original key in place.
set -euo pipefail

stop() { echo "STOPPED: $1" >&2; exit 1; }
key=${1:?give the path of the GitHub App key}
installed=/etc/pilot-publisher/app.pem
here=$(cd "$(dirname "$0")/.." && pwd)
[ "$(id -u)" = 0 ] || stop "run this with sudo"
[ -f "$key" ] || stop "no key at $key"

# The AI accounts must not be able to choose the publisher's code or read its key.
# hermes runs the worker. The project agents run as assistant, if it exists.
as() { runuser -u "$1" -- "${@:2}" 2>/dev/null; }
accounts=(hermes)
if id assistant >/dev/null 2>&1; then accounts+=(assistant); fi
for account in "${accounts[@]}"; do
    as "$account" true || stop "cannot run a command as $account, so nothing can be checked"
    as "$account" test -r "$key" && stop "$account can read $key"
    for path in "$here" "$here"/*.py "$here/deploy" "$here"/deploy/*; do
        as "$account" test -w "$path" && stop "$account can change $path"
    done
done
owner=$(stat -c %U "$here")
[ "$owner" != hermes ] || stop "this checkout belongs to hermes"

# Assign first: a git command that fails inside [ ] would look like a clean checkout.
as_owner() { runuser -u "$owner" -- git -C "$here" "$@"; }
changes=$(as_owner status --porcelain) || stop "git cannot read this checkout"
head=$(as_owner rev-parse HEAD) || stop "git cannot read this checkout"
main=$(as_owner rev-parse origin/main) || stop "origin/main is unknown"
[ -z "$changes" ] || stop "this checkout has local changes"
[ -n "$head" ] && [ "$head" = "$main" ] || stop "this checkout is not at origin/main"
/usr/bin/python3 -I -c 'import jwt, requests, cryptography'

id pilot-publisher >/dev/null 2>&1 ||
    useradd --system --user-group --no-create-home --home-dir /nonexistent \
        --shell /usr/sbin/nologin pilot-publisher

# Only root can change the program or read the key. systemd hands the key to the service.
install -d -o root -g root -m 755 /opt/pilot-publisher /srv/pilot
install -o root -g root -m 644 "$here/publisher.py" "$here/order.py" /opt/pilot-publisher/
install -d -o root -g root -m 700 /etc/pilot-publisher
[ "$key" -ef "$installed" ] || install -o root -g root -m 600 "$key" "$installed"

# Each account writes one directory and can only read the other.
# The pilot uses /srv/pilot itself, every project a folder below it.
install -d -o root -g root -m 755 /srv/pilot/webapp
for place in /srv/pilot /srv/pilot/webapp; do
    install -d -o pilot-publisher -g hermes -m 2750 "$place/inbox"
    install -d -o hermes -g pilot-publisher -m 2750 "$place/outbox"
done

# The project agents run as assistant. They can read how an order stands, and
# check a text with the rules of the publisher. They get no key and no inbox.
if [ "${#accounts[@]}" = 2 ]; then
    install -d -o pilot-publisher -g "$(id -gn assistant)" -m 2750 /srv/pilot/webapp/status
    printf '%s\n' '#!/bin/sh' \
        'exec /usr/bin/python3 -B /opt/pilot-publisher/order.py "$@"' \
        >/usr/local/bin/pilot-order
    chmod 755 /usr/local/bin/pilot-order
    for place in /srv/pilot/{inbox,outbox} /srv/pilot/webapp/{inbox,outbox,status}; do
        as assistant test -w "$place" && stop "assistant can write to $place"
    done
    as assistant test -r /srv/pilot/webapp/status || stop "assistant cannot read the state"
fi

install -o root -g root -m 644 "$here/deploy/pilot-publisher.service" \
    "$here/deploy/pilot-publisher.timer" /etc/systemd/system/
systemctl daemon-reload

for account in "${accounts[@]}"; do
    as "$account" test -r "$installed" && stop "$account can read the installed key"
done
echo "Installed from commit ${head:0:7}. No AI account can read the key: ${accounts[*]}."
if systemctl is-active --quiet pilot-publisher.timer; then
    echo "The timer is already active. Its next run uses this version."
else
    echo "Nothing is running yet."
    echo "Start with: sudo systemctl enable --now pilot-publisher.timer"
fi
