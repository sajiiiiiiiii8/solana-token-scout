# Solana Token Scout

Built by [sajiiiiiiii8](https://x.com/sajiiiiiiii8) for the CoinGecko × Superteam Long Tail hackathon

Built from December 11, 2026 for the CoinGecko × Superteam Long Tail hackathon.

**Track:** Analytics, Data and Media

Solana Token Scout is a Telegram bot that reads CoinGecko market and onchain data for Solana tokens, watches a mint for a price move, and values a Solana wallet. It is a small chat tool, not a trading product.

Data by CoinGecko API

Data replies end with `Market data powered by CoinGecko API.` and the not-financial-advice line. Help and this page keep the hackathon line `Data by CoinGecko API`.

## The problem

Checking a Solana mint means jumping between a price page, a pool page, and a wallet explorer. The numbers live in different products, and a chat conversation has nowhere to put them. Solana Token Scout answers the same questions inside Telegram: what the token is doing right now, which pools are active, and what a wallet holds.

## Who it is for

Someone in a Telegram chat who already has a ticker, a mint, or a Solana address. They want a current read and, if they ask for it, a message when that mint moves by a percent they choose. The bot does not tell them what to buy or sell, and it does not predict prices.

## Solana

`/wallet` is the Solana part of the product, and it is required for a reply to be complete.

Give it any Solana account address. The bot calls a public JSON-RPC endpoint (`SOLANA_RPC_URL`, default `https://api.mainnet-beta.solana.com`) and reads:

- native SOL with `getBalance`
- SPL token accounts with `getTokenAccountsByOwner` on the Token program (`TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA`)
- Token-2022 accounts on `TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb`

It does not ask for a seed phrase, a private key, or a signature. Balances stay on the RPC response. USD figures come from CoinGecko's onchain token price for each mint:

`GET /api/v3/onchain/simple/networks/solana/token_price/{addresses}?include_24hr_price_change=true`

Native SOL is valued at the onchain price of wrapped SOL (`So11111111111111111111111111111111111111112`), because that is the Solana mint CoinGecko prices onchain. The same response prices the SPL tokens in the wallet. Up to 25 token balances are priced per reply so a large account does not hammer the API.

## What CoinGecko data drives

Every command that shows a figure is filled from a CoinGecko response. The bot does not invent prices, scores, or pool lists. Replies end with **Data by CoinGecko API**.

| Command | Endpoint | Why this response is the product |
| --- | --- | --- |
| `/price` symbol | `GET /search`, then `GET /coins/{id}` | Turns a ticker into a Solana CoinGecko asset and reads price, 24h change, market cap, and volume from `market_data`. |
| `/price` mint | `GET /coins/solana/contract/{address}` | Same market fields for that mint. If CoinGecko has no asset listing, the bot uses `GET /simple/token_price/solana` and the onchain token payload. |
| `/token` | `GET /onchain/networks/solana/tokens/{address}?include=top_pools` | Price, FDV, market cap, token reserve (liquidity), 24h volume, and the top pools. |
| `/token` | `GET /onchain/networks/solana/tokens/{address}/info` | GT score, mint authority, freeze authority, honeypot flag, holder count, and holder distribution. |
| `/token` | `GET /onchain/networks/solana/tokens/{address}/top_holders` | A short holder list when the plan allows it. A 401 or 404 skips the list and keeps the rest of the reply. |
| `/trending` | `GET /onchain/networks/solana/trending_pools` | The Solana pools GeckoTerminal currently ranks as trending. |
| `/newpools` | `GET /onchain/networks/solana/new_pools` | Pools created in the recent window CoinGecko returns for that route. |
| `/watch` and Price Alerts | `GET /onchain/simple/networks/solana/token_price/{addresses}?include_24hr_price_change=true` | Percent alerts compare this price with a baseline. Target alerts fire once when the price is above or below a USD target. |
| Pool detail button | `GET /onchain/networks/solana/pools/{address}` | One trending pool, with links. |
| New pool token button | `GET /onchain/networks/solana/tokens/{address}` and `/pools` | Opens Token Info for that mint. |
| Wallet activity | Solana `getSignaturesForAddress` | About five recent transactions, with Solscan links. |
| `/wallet` | The same onchain `token_price` route | Multiplies RPC balances by these prices. |

`COINGECKO_PLAN=demo` calls `https://api.coingecko.com/api/v3` and sends `x-cg-demo-api-key` when `COINGECKO_API_KEY` is set.

`COINGECKO_PLAN=pro` calls `https://pro-api.coingecko.com/api/v3` and sends `x-cg-pro-api-key`. That is the host and header for the hackathon Analyst key. If a key is present and the selected host returns HTTP 401, the client retries the other plan once and keeps the plan that answers.

With no key, public CoinGecko routes are used where they allow it. Onchain routes on `api.coingecko.com` that reject keyless calls fall back to the public GeckoTerminal API at `https://api.geckoterminal.com/api/v2` (the same paths without the `/onchain` prefix). Responses are cached briefly, and HTTP 429 is retried with backoff.

## Disclaimer

Not financial advice. This bot does not predict prices. Figures can be delayed, incomplete, or wrong.

## Commands that work

- `/start` and `/menu` open the button menu
- `/help`
- `/price <symbol or mint>`
- `/token <mint>`
- `/trending`
- `/newpools`
- `/watch <mint> <percent>`, `/watches`, `/unwatch <mint>`
- `/wallet <solana address>`

`/watch` stores a percent alert. The menu's Price Alerts flow stores a one-shot target: a mint, a USD price, then Above or Below. Both live in SQLite (`DATA_DIR` or `WATCH_DB_PATH`) and are checked every `WATCH_POLL_SECONDS` (default 90, minimum 30). A target alert is marked triggered after it fires, so it does not fire twice. `MAX_ALERTS` caps active alerts per chat (default 10).

## Menu

`/start` and `/menu` send a bold title, the line "Choose an option:", and one full-width button per row:

1. Trending Pools, each with a pool-detail button
2. New Pools, labeled NEW / unvetted, each with a Token Info button
3. Token Price, with a pick list when several Solana assets match
4. Token Info for a mint
5. Wallet Scanner, including recent signatures
6. Price Alerts: mint, target USD price, then Above or Below
7. Help

Sub-screens include Back to main menu. Slash commands still answer on their own.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp env.example .env
```

`env.example` and `.env.example` are the same template. Put secrets only in `.env`. That file is gitignored. Do not commit `TELEGRAM_BOT_TOKEN` or `COINGECKO_API_KEY`.

For the Analyst key from the organizers:

```bash
COINGECKO_PLAN=pro
COINGECKO_API_KEY=your-analyst-key
```

The display name defaults to `Solana Token Scout` (`BOT_DISPLAY_NAME`). On startup the bot also sends that name to Telegram when the API allows it.

## Run the bot

```bash
python -m bot
```

Docker:

```bash
docker build -t solana-token-scout .
docker run --rm --env-file .env solana-token-scout
```

Render Free Web Service: use this Dockerfile. Render sets `PORT` (often `10000`). The process binds `0.0.0.0:$PORT` and answers `GET` and `HEAD` on `/` and `/health` with `200` and `{"status":"ok"}`. Point the health check at `/health`. When `PORT` is unset, which is the local and test default, the bot does not open a port. The health response is a fixed document and does not include environment variables or tokens.

## Demo mode

Demo mode prints the same reply the chat would send, without a Telegram token. Use it to record a video or to check the live APIs.

```bash
python -m bot.demo start
python -m bot.demo help
python -m bot.demo trending
python -m bot.demo newpools
python -m bot.demo token So11111111111111111111111111111111111111112
python -m bot.demo token JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN
python -m bot.demo price JUP
python -m bot.demo wallet <solana address>
python -m bot.demo watch <mint> <percent>
```

`watch` writes the alert to `WATCH_DB_PATH` and prints the confirmation. The running bot's background job is what sends the later message.

Add `--html` to print the Telegram HTML instead of the plain-text rendering.

In Docker, without a bot token:

```bash
docker run --rm solana-token-scout python -m bot.demo trending
```

## Tests

```bash
python -m unittest discover -s tests -t .
PYTHONPATH=. python scripts/live_smoke.py
```

Unit tests do not call the network. `live_smoke.py` calls public CoinGecko, GeckoTerminal, and Solana RPC endpoints for trending, new pools, JUP price, JUP token info, a public wallet, and one pool detail. It does not start Telegram polling.

## Verified live output

Captured December 11, 2026 with no CoinGecko API key. Onchain routes on `api.coingecko.com` returned HTTP 401, and the bot read the public GeckoTerminal API instead. `/wallet` used `https://api.mainnet-beta.solana.com`. The top-holder list returned HTTP 401 without a key; holder count, distribution, and authority flags still came from the token info route.

### `python -m bot.demo trending`

```text
Trending Solana pools

1. TWO / SOL (https://www.geckoterminal.com/solana/pools/HdngvFTYVLFETcmv5ND3G3upH4yNR5r6NLyFUJtYD5mo)
Price $0.001552 · 24h +151.50%
Liq $97.22K · Vol $3.27M · FDV $1.46M
PumpSwap
HdngvFTYVLFETcmv5ND3G3upH4yNR5r6NLyFUJtYD5mo

2. QEPE / WBTC (https://www.geckoterminal.com/solana/pools/ctAdHpqLb6XFdKMjhKHRnv28uP6pe3f66ABUDv7CKhG)
Price $0.000164 · 24h -80.07%
Liq $41.03K · Vol $3.98M · FDV $162.33K
PumpSwap
ctAdHpqLb6XFdKMjhKHRnv28uP6pe3f66ABUDv7CKhG

3. bob / SOL (https://www.geckoterminal.com/solana/pools/AhmnZve8AngAptHaQUxbxzKh47LnBGrUfY8WZS5MoT1G)
Price $0.0000946995 · 24h +314.01%
Liq $21.66K · Vol $2.30M · FDV $91.87K
PumpSwap
AhmnZve8AngAptHaQUxbxzKh47LnBGrUfY8WZS5MoT1G

4. PINO / SOL (https://www.geckoterminal.com/solana/pools/BHKyty1uDDxSwAkhkefn8ZwNQZjfQrmC672D2UW874dD)
Price $0.001860 · 24h +18.91%
Liq $100.19K · Vol $402.63K · FDV $1.70M
PumpSwap
BHKyty1uDDxSwAkhkefn8ZwNQZjfQrmC672D2UW874dD

5. FUNNY / SOL (https://www.geckoterminal.com/solana/pools/DNbigxWkHfPoV3e2VXgdAFD1vNHu1tkhNB7qBxYAUFgc)
Price $0.000517 · 24h +35.13%
Liq $45.85K · Vol $78.70K · FDV $492.91K
PumpSwap
DNbigxWkHfPoV3e2VXgdAFD1vNHu1tkhNB7qBxYAUFgc

6. CLAUDIA / SOL (https://www.geckoterminal.com/solana/pools/Fe7bpDYCs74GqiCUF14HwgUMToPKV1d9mDYVX5BTohFr)
Price $0.0119 · 24h -9.66%
Liq $499.24K · Vol $777.39K · FDV $11.16M
PumpSwap
Fe7bpDYCs74GqiCUF14HwgUMToPKV1d9mDYVX5BTohFr

7. SHRINCS / WBTC (https://www.geckoterminal.com/solana/pools/FV7dYygZZS9vKmZxSeCqUrNNkUXBBCurWaQM2rTqgSNc)
Price $0.0000630872 · 24h -17.85%
Liq $22.52K · Vol $1.83M · FDV $60.94K
PumpSwap
FV7dYygZZS9vKmZxSeCqUrNNkUXBBCurWaQM2rTqgSNc

8. Punch / SOL (https://www.geckoterminal.com/solana/pools/A6KHMiFzn9AM7VKBtVP4fZNY9bCo2jP63R9dphaW1vrq)
Price $0.000419 · 24h +43.61%
Liq $130.43K · Vol $335.16K · FDV $418.99K
PumpSwap
A6KHMiFzn9AM7VKBtVP4fZNY9bCo2jP63R9dphaW1vrq

Data by CoinGecko API
Not financial advice. This bot does not predict prices. Figures can be delayed, incomplete, or wrong.
```

### `python -m bot.demo newpools`

```text
Newest Solana pools

1. Starknet / SOL (https://www.geckoterminal.com/solana/pools/Gdas2Yxx4TYttgRzHVv9remww4gDXpcMiDuMjcGRrS5J)
Price $0.0000040576 · 24h +0.00%
Liq n/a · Vol $19.95 · FDV $4,016.92
Pump.fun · 2026-12-11 03:10:02 UTC
Gdas2Yxx4TYttgRzHVv9remww4gDXpcMiDuMjcGRrS5J

2. Milions / SOL (https://www.geckoterminal.com/solana/pools/8jzm9NpnwnSgopwmThcj45CphJ9VC9E5x35yrpcdBqti)
Price $0.0000011857 · 24h +0.00%
Liq n/a · Vol $1.32 · FDV $2,948.89
Pump.fun · 2026-12-11 03:10:02 UTC
8jzm9NpnwnSgopwmThcj45CphJ9VC9E5x35yrpcdBqti

3. SCRVAN / SOL (https://www.geckoterminal.com/solana/pools/88xRDCbZaU4Ps61Jh8b2zCYzf8dHktctt23dtZ7QgMgS)
Price $0.0000027459 · 24h +0.00%
Liq n/a · Vol $17.15 · FDV $3,268.77
Pump.fun · 2026-12-11 03:10:01 UTC
88xRDCbZaU4Ps61Jh8b2zCYzf8dHktctt23dtZ7QgMgS

4. INUX / SOL (https://www.geckoterminal.com/solana/pools/5NDc6eXQT2GTVnSgV9BrMLnU7bSVs8UY4NfpHZk9P3kh)
Price $0.0000016865 · 24h +0.00%
Liq n/a · Vol $1.41 · FDV $2,364.11
Pump.fun · 2026-12-11 03:09:57 UTC
5NDc6eXQT2GTVnSgV9BrMLnU7bSVs8UY4NfpHZk9P3kh

5. DICE / SOL (https://www.geckoterminal.com/solana/pools/DFNNRQjzZgcjandYRH5q3ZbCp8KF4kY4eRqZeZDCbfjW)
Price $0.0000007117 · 24h +0.00%
Liq $954.39 · Vol $1.21 · FDV $3,251.31
Pump.fun · 2026-12-11 03:09:55 UTC
DFNNRQjzZgcjandYRH5q3ZbCp8KF4kY4eRqZeZDCbfjW

6. $RAT / SOL (https://www.geckoterminal.com/solana/pools/HPca3uUbDREtZpNbBsnqd6FNAHLvRgGKyhvKdqXivG61)
Price $0.0000014908 · 24h +26.34%
Liq $1,182.42 · Vol $89.47 · FDV $4,225.25
Pump.fun · 2026-12-11 03:09:54 UTC
HPca3uUbDREtZpNbBsnqd6FNAHLvRgGKyhvKdqXivG61

7. STEVE / SOL (https://www.geckoterminal.com/solana/pools/CzwNUjwesyT84vAHy7Djth5rkjzTAF4jxdcZN5wGtDfN)
Price $0.0000016213 · 24h +0.00%
Liq n/a · Vol $2.36 · FDV $1,621.33
Pump.fun · 2026-12-11 03:09:45 UTC
CzwNUjwesyT84vAHy7Djth5rkjzTAF4jxdcZN5wGtDfN

8. SCRVAN / SOL (https://www.geckoterminal.com/solana/pools/EuYqgF91siAykQd162Bacje4QPdQpr8oNnHJQsBFMfyL)
Price $0.0000031461 · 24h +116.67%
Liq $2,792.51 · Vol $2,082.81 · FDV $7,043.00
Pump.fun · 2026-12-11 03:09:38 UTC
EuYqgF91siAykQd162Bacje4QPdQpr8oNnHJQsBFMfyL

Data by CoinGecko API
Not financial advice. This bot does not predict prices. Figures can be delayed, incomplete, or wrong.
```

### `python -m bot.demo token So11111111111111111111111111111111111111112`

```text
Wrapped SOL (SOL) (https://www.geckoterminal.com/solana/tokens/So11111111111111111111111111111111111111112)
Mint: So11111111111111111111111111111111111111112
Price: $58.3712
FDV $818.68M · MCap $820.33M
Liquidity $15.67B · Vol 24h $2.10B
Liquidity is this token's reserve across its pools.

Top pools
1. MONERO / SOL (https://www.geckoterminal.com/solana/pools/HWwd82pM8UbLybbBMfCnBKJNikThREAF8nHTh9Jp9g8c) · Liq $1.84B · Vol $4.01M
2. MONERO / SOL (https://www.geckoterminal.com/solana/pools/7Bqxw8DRkHJc1iGcxbXJFqH9NPtJABetRSFQJsPEYaJp) · Liq $1.69B · Vol $2.15M
3. MONERO / SOL (https://www.geckoterminal.com/solana/pools/E7g5wowF7tcqNgsdtBkrYxaR4vCKL1WpqUYtkskPRGya) · Liq $914.26M · Vol $3.88M

Security and holders
GT score: 89.6 · GT verified
Mint authority: disabled
Freeze authority: disabled
Honeypot: unknown
Holders: 3,918,442
Distribution: top 10 59.74% · 11–20 4.71% · 21–40 3.82% · rest 31.74%

Data by CoinGecko API
Not financial advice. This bot does not predict prices. Figures can be delayed, incomplete, or wrong.
```

### `python -m bot.demo token JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN`

```text
Jupiter (JUP) (https://www.geckoterminal.com/solana/tokens/JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN)
Mint: JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN
Price: $0.1922
FDV $1.32B · MCap $638.05M
Liquidity $3.15M · Vol 24h $2.78M
Liquidity is this token's reserve across its pools.

Top pools
1. JUP / SOL (https://www.geckoterminal.com/solana/pools/C8Gr6AUuq9hEdSYJzoEpNcdjpojPZwqG5MtQbeouNNwg) · Liq $1.34M · Vol $688.98K
2. JUP / SOL (https://www.geckoterminal.com/solana/pools/C1MgLojNLWBKADvu9BHdtgzz1oZX4dZ5zGdGcgvvW8Wz) · Liq $404.38K · Vol $1.37M
3. JUP / USDC (https://www.geckoterminal.com/solana/pools/HfgjZDmexhFVD28Vkb1NbQwWeXP3uDcVTLPjSGHmRHhL) · Liq $174.07K · Vol $109.07K

Security and holders
GT score: 89.6 · GT verified
Mint authority: disabled
Freeze authority: disabled
Honeypot: unknown
Holders: 824,519
Distribution: top 10 64.71% · 11–20 6.45% · 21–40 5.63% · rest 23.21%

Data by CoinGecko API
Not financial advice. This bot does not predict prices. Figures can be delayed, incomplete, or wrong.
```

### `python -m bot.demo price JUP`

```text
Jupiter (JUP) (https://www.coingecko.com/en/coins/jupiter-exchange-solana)
Price: $0.1918
24h: -6.56%
Market cap: $636.58M
Volume 24h: $37.09M
Mint: JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN

Data by CoinGecko API
Not financial advice. This bot does not predict prices. Figures can be delayed, incomplete, or wrong.
```

### `python -m bot.demo price So11111111111111111111111111111111111111112`

```text
Wrapped SOL (WSOL) (https://www.coingecko.com/en/coins/wrapped-solana)
Price: $57.8000
24h: -5.16%
Market cap: $813.44M
Volume 24h: $243.06M
Mint: So11111111111111111111111111111111111111112

Data by CoinGecko API
Not financial advice. This bot does not predict prices. Figures can be delayed, incomplete, or wrong.
```

### `python -m bot.demo wallet vines1vzrYbzLMRdu58ou5XTby4qAqVRLmqo36NKPTg`

```text
Wallet vine…KPTg (https://solscan.io/account/vines1vzrYbzLMRdu58ou5XTby4qAqVRLmqo36NKPTg)
vines1vzrYbzLMRdu58ou5XTby4qAqVRLmqo36NKPTg

SOL: 0.039869 ($2.33)

Tokens
1. USDC — 127.11 ($127.31)
   EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v
2. SMOG — 29.6212 ($0.0009)
   FS66v5XYtJAFo14LiPz5HT93EUMAHmYipCfQhLpU4ss8
3. SI — 50 ($0.0005)
   Fxgdfsy1Z5Mvh53o69s2Ev6TGxtAJ1RQ5RJ5moCpKmQZ
4. FATCAT — 115 ($0.0002)
   55USDUivJLe4L1kY64XK1nDPAqbphG6nRpTjk2iZ5PwG
5. $ƧOЯⱯ — 1.05M (no CoinGecko price)
   FbvoNxSK7tcWhgk8B57DLYWEfLagZN2qBnaUDNi18ZAc
6. C4TJ…4XjE — 16 (no CoinGecko price)
   C4TJbSnUyhdKhAV2emVPMbFfazHRSXvY2sQvk3sh4XjE
7. HyU5…2fBL — 1 (no CoinGecko price)
   HyU5k4ZKMkLNnbuZDAGvwxTXbxubAcdJNYcotAre2fBL

Valued total (shown): $129.64

Data by CoinGecko API
Balances are read from a public Solana RPC. USD values use CoinGecko onchain token prices. SOL is valued at the wrapped SOL mint.
Not financial advice. This bot does not predict prices. Figures can be delayed, incomplete, or wrong.
```

### `python -m bot.demo watch JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN 5`

```text
Solana Token Scout
Watching JUP for a 5% move.
Mint: JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN
Baseline: $0.1922
This chat is notified when the price moves at least that far from the baseline.

Data by CoinGecko API
Not financial advice. This bot does not predict prices. Figures can be delayed, incomplete, or wrong.
```

