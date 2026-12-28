#!/bin/sh
# PyKX reads KDB_LICENSE_B64 only in an interactive session, so write the
# licence to a file here, at run time. It is never part of the image.
set -eu
if [ -n "${KDB_LICENSE_B64:-}" ]; then
    export QLIC=/tmp/qlic
    mkdir -p "$QLIC"
    (umask 077; printf '%s' "$KDB_LICENSE_B64" | base64 -d > "$QLIC/kc.lic")
fi
# The live replay, for /positions and /bars. If it stops, they answer 503 and
# the rest of the API carries on.
python -m tradequality.live --synthetic --q /usr/local/bin/q &
exec python -m tradequality.api --synthetic --host 0.0.0.0
