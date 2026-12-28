# The HTTP API on made-up ticks. It copies no tick data and no KDB-X licence;
# pass the licence when it runs, as KDB_LICENSE_B64.
FROM python:3.13-slim

WORKDIR /app

COPY requirements-server.txt .
RUN pip install --no-cache-dir -r requirements-server.txt

COPY tradequality/ tradequality/
COPY orders.json .
COPY scripts/start-server.sh scripts/

EXPOSE 8100
CMD ["sh", "scripts/start-server.sh"]
