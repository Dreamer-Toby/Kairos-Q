# Daily chart assets

- `daily_chart.html`: Kairos daily chart controls and local data rendering.
- `lightweight-charts-5.2.1.js`: unmodified production standalone distribution from
  https://registry.npmjs.org/lightweight-charts/-/lightweight-charts-5.2.1.tgz
- SHA-256: `e21cc5caa0226ef30bd8549c50b9ef926615f2a4ee6b4e486353477a55f598cf`
- Apache-2.0 license from the package; NOTICE from the corresponding upstream tag:
  https://github.com/tradingview/lightweight-charts/blob/v5.2.1/NOTICE

The chart includes the TradingView attribution and link. The JavaScript and data
are embedded locally by `daily_chart.py`; runtime CDN access is not required.
