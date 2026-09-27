"""Run from the project root: python -m scripts.sync_daily."""
from src.data.watchlist import sync_watchlist


def main() -> None:
    rows = sync_watchlist()
    for row in rows:
        print(f"{row['标的']}  {row['状态']}  {row['日线数']} bars  {row['说明']}")
    if any(row["状态"] != "已同步" for row in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
