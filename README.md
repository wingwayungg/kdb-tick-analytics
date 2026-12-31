# Stock Trade Analytics

![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white)
![KDB-X / q](https://img.shields.io/badge/KDB--X%20%2F%20q-1E3A64)
![pandas](https://img.shields.io/badge/pandas-150458?logo=pandas&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Jupyter](https://img.shields.io/badge/Jupyter-F37626?logo=jupyter&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)

**Did a stock order get a good price?** This project stores stock market data in KDB-X,
a database built for finance, replays it as if the market were live, and measures how
much each order really cost.

## See the demos

- 📈 **[Live market replay](live_market_replay.ipynb)**: an hour of trading streamed into a real-time database
- 🔍 **[Order quality check](order_execution_quality.ipynb)**: VWAP and slippage explained, using one order

*They open in your browser, with nothing to install.*

[![Stock price chart with one candle per minute](docs/live-candles.png)](live_market_replay.ipynb)

*Made-up prices, for demonstration.*

## How it works

```mermaid
flowchart TD
    L["<b>Market data: local</b><br/>Interactive Brokers"] --> B[("<b>Database</b><br/>KDB-X")]
    S["<b>Market data: cloud</b><br/>Synthetic (made-up)"] --> B
    B --> C["<b>Live replay</b><br/>q"]
    B --> D["<b>Order analysis</b><br/>q + Python"]
    C --> E["<b>Charts and web API</b><br/>Python + FastAPI"]
    D --> E
```

## For engineers

[Setup, API, definitions and design notes](docs/TECHNICAL.md)
