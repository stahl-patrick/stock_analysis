#!/bin/sh
set -eu

root="${STOCK_ANALYSIS_ROOT:?}"

# Refuse to run unless the data root is a real mount; otherwise downloads and models
# would silently land in the container's writable layer or fail late.
if ! awk -v target="$root" '$5 == target {found=1} END {exit !found}' /proc/self/mountinfo; then
    echo "entrypoint: $root is not a mount point; refusing to run" >&2
    exit 70
fi
if [ -n "${STOCK_ANALYSIS_REQUIRED_FSTYPE:-}" ] && ! awk -v target="$root" -v fstype="$STOCK_ANALYSIS_REQUIRED_FSTYPE" \
    '$5 == target { for (i = 7; i <= NF; i++) if ($i == "-") { if ($(i + 1) == fstype) found=1; break } } END {exit !found}' \
    /proc/self/mountinfo; then
    echo "entrypoint: $root is not a $STOCK_ANALYSIS_REQUIRED_FSTYPE mount; refusing to run" >&2
    exit 71
fi
if [ ! -r /app/.env ]; then
    echo "entrypoint: configuration /app/.env is not readable; refusing to run" >&2
    exit 72
fi

for directory in data temp edgar home tmp; do
    mkdir -p "$root/$directory"
done

exec python "$@"
