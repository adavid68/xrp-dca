"""
XRP Daily DCA Analysis
-----------------------
Fetches recent XRP/USD daily price history from CoinGecko's public API
(no key required), computes a handful of standard technical indicators,
and produces a suggested limit-order price for a "buy the dip" DCA
strategy. Writes data/data.json (today) and data/history.json (rolling
log), plus email_subject.txt / email_body.txt for the notification step.

This is a rules-based, purely technical tool. It is NOT financial advice.
"""

import json
import os
import statistics
import datetime
import urllib.request

COINGECKO_URL = (
    "https://api.coingecko.com/api/v3/coins/ripple/market_chart"
    "?vs_currency=usd&days=200&interval=daily"
)

# Hard ceiling: never suggest a limit price above this, no matter what
# the indicators say. Change via the USER_CEILING env var in the workflow.
CEILING = float(os.environ.get("USER_CEILING", "1.06"))

DATA_DIR = "data"
DATA_FILE = os.path.join(DATA_DIR, "data.json")
HISTORY_FILE = os.path.join(DATA_DIR, "history.json")


def fetch_prices():
    req = urllib.request.Request(
        COINGECKO_URL, headers={"User-Agent": "xrp-dca-dashboard/1.0"}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode())
    # payload["prices"] is a list of [timestamp_ms, price]
    return [p[1] for p in payload["prices"]]


def sma(values, window):
    if len(values) < window:
        return None
    return sum(values[-window:]) / window


def stdev(values, window):
    if len(values) < window:
        return None
    return statistics.pstdev(values[-window:])


def rsi(values, period=14):
    if len(values) < period + 1:
        return None
    gains, losses = [], []
    for i in range(-period, 0):
        change = values[i] - values[i - 1]
        (gains if change >= 0 else losses).append(abs(change))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def analyze(prices):
    current = prices[-1]
    sma20 = sma(prices, 20)
    sma50 = sma(prices, 50)
    std20 = stdev(prices, 20)
    lower_band = (sma20 - 2 * std20) if (sma20 is not None and std20 is not None) else None

    recent_30 = prices[-30:] if len(prices) >= 30 else prices
    support = min(recent_30)
    resistance = max(recent_30)
    rsi14 = rsi(prices, 14)

    if sma20 is not None and sma50 is not None:
        if sma20 > sma50 * 1.01:
            trend = "uptrend"
        elif sma20 < sma50 * 0.99:
            trend = "downtrend"
        else:
            trend = "sideways"
    else:
        trend = "insufficient data"

    # Base suggestion: average of recent support, lower Bollinger band,
    # and a flat 3% discount off current price.
    components = [c for c in [support, lower_band, current * 0.97] if c is not None]
    base_suggestion = sum(components) / len(components)

    # RSI adjustment: oversold -> less discount needed; overbought -> deeper discount.
    if rsi14 is not None:
        if rsi14 < 30:
            base_suggestion = max(base_suggestion, current * 0.99)
        elif rsi14 > 70:
            base_suggestion = min(base_suggestion, current * 0.93)

    suggested = round(min(base_suggestion, CEILING), 4)

    rationale_parts = []
    if sma20 is not None and sma50 is not None:
        rationale_parts.append(
            f"XRP is trading at ${current:.4f}, in a {trend} "
            f"(20-day SMA ${sma20:.4f} vs 50-day SMA ${sma50:.4f})."
        )
    else:
        rationale_parts.append(f"XRP is trading at ${current:.4f}.")
    rationale_parts.append(
        f"30-day range: support ${support:.4f}, resistance ${resistance:.4f}."
    )
    if rsi14 is not None:
        rsi_label = "oversold" if rsi14 < 30 else "overbought" if rsi14 > 70 else "neutral"
        rationale_parts.append(f"RSI(14) is {rsi14:.1f} ({rsi_label}).")
    if suggested == CEILING:
        rationale_parts.append(f"Your ${CEILING:.2f} ceiling was applied as a hard cap.")

    return {
        "date": datetime.date.today().isoformat(),
        "current_price": round(current, 4),
        "suggested_limit": suggested,
        "support": round(support, 4),
        "resistance": round(resistance, 4),
        "sma20": round(sma20, 4) if sma20 is not None else None,
        "sma50": round(sma50, 4) if sma50 is not None else None,
        "rsi14": round(rsi14, 1) if rsi14 is not None else None,
        "trend": trend,
        "ceiling": CEILING,
        "rationale": " ".join(rationale_parts),
    }


def load_history():
    if os.path.exists(HISTORY_FILE):
        with open(HISTORY_FILE) as f:
            return json.load(f)
    return []


def save_all(entry):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(DATA_FILE, "w") as f:
        json.dump(entry, f, indent=2)

    history = [h for h in load_history() if h["date"] != entry["date"]]
    history.append(entry)
    history = history[-90:]  # keep the last 90 days
    with open(HISTORY_FILE, "w") as f:
        json.dump(history, f, indent=2)


def write_email_files(entry):
    lines = [
        f"XRP Daily DCA Suggestion -- {entry['date']}",
        "",
        f"Suggested limit order: ${entry['suggested_limit']:.4f}",
        f"Current price:         ${entry['current_price']:.4f}",
        f"Trend:                 {entry['trend']}",
        f"Support / Resistance:  ${entry['support']:.4f} / ${entry['resistance']:.4f}",
        f"RSI(14):               {entry['rsi14']}",
        "",
        entry["rationale"],
        "",
        "Not financial advice -- an educational, rules-based tool using public market data.",
    ]
    with open("email_body.txt", "w") as f:
        f.write("\n".join(lines))
    with open("email_subject.txt", "w") as f:
        f.write(f"XRP limit order today: ${entry['suggested_limit']:.4f}")


def main():
    prices = fetch_prices()
    entry = analyze(prices)
    save_all(entry)
    write_email_files(entry)
    print(json.dumps(entry, indent=2))


if __name__ == "__main__":
    main()
