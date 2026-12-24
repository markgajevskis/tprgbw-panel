#!/bin/bash
# Copies the panel app to the Pi, builds it there and starts it. If it is installed already, it is updated.
#
#   pi/deploy.sh                         to root@homeassistant.local
#   pi/deploy.sh root@192.0.2.10         to another address
#   SSH_KEY=~/.ssh/my_key pi/deploy.sh   with a certain key
set -euo pipefail

host=${1:-root@homeassistant.local}
app=local_tprgbw_panel
folder=/local_apps/tprgbw_panel
source=$(cd "$(dirname "$0")/../tprgbw_panel" && pwd)

on_pi() { ssh ${SSH_KEY:+-i "$SSH_KEY" -o IdentitiesOnly=yes} ${SSH_OPTIONS:-} "$host" "$@"; }

echo "Copying to $host:$folder"
# With an `image` in config.yaml, Home Assistant would download the published app instead of building this one.
tar -C "$source" --exclude=__pycache__ -cz . | on_pi "rm -rf $folder.new && mkdir $folder.new \
  && tar -xz -C $folder.new && sed -i '/^image:/d' $folder.new/config.yaml && rm -rf $folder && mv $folder.new $folder"

echo "Building and starting, this takes a few minutes the first time"
on_pi "bash -l -s" <<END | sed -n 's/^> //p'
say() { echo "> \$*"; }
info() { ha apps info $app --raw-json | jq -r ".data.\$1 // empty"; }
try() { local output; output=\$(ha "\$@" 2>&1) || { say "ha \$* failed:"; sed 's/^/> /' <<<"\$output"; exit 1; }; }
# Reading the app store again can take longer than the command waits, then the second try succeeds.
ha store reload >/dev/null 2>&1 || { say "the app store is slow, trying once more"; sleep 20; try store reload; }
if [ -z "\$(info version)" ]; then try store apps install $app
elif [ "\$(info update_available)" = true ]; then try store apps update $app
else try apps rebuild $app; fi
[ "\$(info state)" = started ] || try apps start $app
sleep 5
say "$app \$(info version): \$(info state)"
[ "\$(info state)" = started ]
END
