# syntax=docker/dockerfile:1
# The HTTP API and a live replay, both on made-up ticks. It copies no tick data
# and no KDB-X licence; pass the licence when it runs, as KDB_LICENSE_B64.

# tp.q and rdb.q need a q of their own, not the one inside PyKX.
FROM python:3.13-slim AS q
ADD --checksum=sha256:08fda8138243df03bf66e31534b47282bcfa14c3ad897f2fc4493461280a990c \
    https://portal.dl.kx.com/assets/raw/kdb-x/kdb-x/5.0.20261216/l64.zip /tmp/l64.zip
RUN python -m zipfile -e /tmp/l64.zip /tmp/q

FROM python:3.13-slim

WORKDIR /app

COPY requirements-server.txt .
RUN pip install --no-cache-dir -r requirements-server.txt

COPY --from=q --chmod=755 /tmp/q/l64/q /usr/local/bin/q
COPY tradequality/ tradequality/
COPY orders.json .
COPY scripts/start-server.sh scripts/

EXPOSE 8100
CMD ["sh", "scripts/start-server.sh"]
