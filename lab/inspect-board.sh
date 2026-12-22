#!/bin/sh
# Run through SSH on an approved board. Omit addresses, hostnames and serials.
set -u
if [ -r /proc/device-tree/model ]; then
    printf 'Model: '
    tr -d '\000' </proc/device-tree/model
    printf '\n'
fi
grep '^PRETTY_NAME=' /etc/os-release
printf 'Kernel architecture: '
uname -m
printf 'Userspace bits: '
getconf LONG_BIT
awk '/^MemTotal:|^MemAvailable:/ {print $1, int($2/1024), "MiB"}' /proc/meminfo
df -Pm "$HOME" /var/lib | awk 'NR > 1 {print "Free MiB on", $6, $4}'
printf 'Clock synchronized: '
timedatectl show -p NTPSynchronized --value 2>/dev/null || echo unknown
if command -v vcgencmd >/dev/null; then
    vcgencmd measure_temp
    vcgencmd get_throttled
fi
for tool in python3 ssh docker tar sha256sum; do
    command -v "$tool" >/dev/null || echo "Missing: $tool"
done
if command -v python3 >/dev/null; then
    python3 -B -c 'import sys; print(sys.version.split()[0]); import venv, ensurepip; print("venv and ensurepip present")' 2>/dev/null || echo "Check venv support"
fi
if command -v ss >/dev/null; then
    ss -ltnH | awk '$4 ~ /:(28000|28883)$/ {split($4,a,":"); print "Occupied TCP port",a[length(a)]}'
fi
if command -v docker >/dev/null; then
    docker compose version 2>/dev/null || echo "Compose unavailable"
    if docker --host unix:///var/run/docker.sock info --format 'Docker {{.ServerVersion}} {{.Architecture}}' 2>/dev/null; then
        docker --host unix:///var/run/docker.sock ps -aq --filter label=com.docker.compose.project=phoqpi | awk 'END {print "Existing phoqpi containers:", NR}'
        docker --host unix:///var/run/docker.sock volume ls -q --filter name=phoqpi | awk 'END {print "Matching volumes:", NR}'
    else
        echo "System Docker socket unavailable to this user"
    fi
fi
