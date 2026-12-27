# Kalshi Bitcoin dashboard

A dashboard for Kalshi's 15-minute Bitcoin market. It shows the price against the target, the chance of finishing up, and how the last windows ended.

It runs on your own computer. It only reads data and never places orders.

## 1. Install

You need [Git](https://git-scm.com/downloads) and uv. uv installs Python and everything else for you.

Install uv on Mac or Linux:

```
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Install uv on Windows (PowerShell):

```
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Close the terminal, open a new one, and download the project:

```
git clone https://github.com/YOUR-USERNAME/kalsi_bitcoin.git
cd kalsi_bitcoin
uv sync
```

## 2. Run the simple dashboard (no key needed)

```
uv run python -m kalsi_bitcoin.dashboard
```

Open http://localhost:8050 in your browser. Press Ctrl+C in the terminal to stop.

## 3. Run the live dashboard (needs a Kalshi key)

This one updates every second and adds candles, indicators and zoom.

1. Log in to Kalshi, open https://kalshi.com/account/profile, and create an API key. A key file downloads, and you see a Key ID.
2. In your home folder, make a folder called `.kalshi`. Move the key file there and rename it to `private_key.pem`.
3. In the project folder, make a file called `.env` with these two lines:

```
KALSHI_KEY_ID=paste-your-key-id-here
KALSHI_KEY_FILE=~/.kalshi/private_key.pem
```

4. Check the key:

```
uv run python -m kalsi_bitcoin.dashboard_live check
```

5. If it says `Key: accepted`, start the dashboard and open http://localhost:8051:

```
uv run python -m kalsi_bitcoin.dashboard_live
```

Never share your key file or your `.env` file. Git ignores both.

## If something goes wrong

| Message | What to do |
|---|---|
| `uv: command not found` | Close the terminal and open a new one |
| `KALSHI_KEY_ID is missing` | Check that `.env` is in the project folder and has both lines |
| `Key: refused (401)` | The Key ID and the key file must belong to the same key |
| `Address already in use` | The dashboard is already running in another terminal |
| `429` or "slow down" | Run only one dashboard at a time and wait a minute |

## Good to know

- The Buy signal lost money in our tests. Do not trade on it.
- Kalshi's own prices were more accurate than this model.
- Kalshi's Developer Agreement limits sharing its data, so run your own copy instead of putting the dashboard on a public website.

## Credit

The volatility formula follows [milestgg/BTC15min](https://github.com/milestgg/BTC15min), MIT License, Copyright (c) 2026 milestgg.