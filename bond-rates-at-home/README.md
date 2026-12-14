# Rate of Change — Bond yields, made personal

A static, responsive editorial microsite comparing US and UK 10-year government bond yields for 2016–2025 and explaining why long-term borrowing costs matter to households. Open `index.html` directly or serve this folder with any static HTTP server, for example `python3 -m http.server 8000 --directory bond-rates-at-home`.

## Product brief

- **Audience:** curious adults and households who encounter bond yields in financial news but do not work in markets.
- **Problem:** a yield chart is abstract; readers don't know whether it affects their next mortgage payment, savings account, pension or budget.
- **Promise:** translate a decade of rate movements into practical context without conflating bond yields, policy rates or retail products.
- **Journey:** narrative hook → long-term chart → household pathways → interactive mortgage sensitivity illustration → checklist → transparent sources.
- **Success signal:** readers can explain what a 10-year yield is, name one indirect household channel, and identify their next rate-reset date.

## Evidence and interpretation

The US series is FRED DGS10: Federal Reserve daily 10-year Treasury constant-maturity yields, percent, not seasonally adjusted. The UK series is FRED IRLTLT01GBM156N: OECD Main Economic Indicators monthly 10-year long-term government bond yields for the UK, percent, not seasonally adjusted. The plotted annual values are means of observations by calendar year (US daily; UK monthly). These are related benchmarks but not perfectly synchronous or method-identical; use them for broad context, not a trade signal.

Primary series pages:
- https://fred.stlouisfed.org/series/DGS10
- https://fred.stlouisfed.org/series/IRLTLT01GBM156N
- FRED graph CSV used for calculations: `https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10&cosd=2016-01-01&coed=2025-12-31` and replace `DGS10` with `IRLTLT01GBM156N` for UK.
- Bank of England's official explanation of UK yield curves, types and limits: https://www.bankofengland.co.uk/statistics/yield-curves

The page makes no claim that a sovereign 10-year yield directly sets a mortgage or savings rate. The mortgage control compares illustrative repayment payments at an assumed 4% starting rate and a selected increase; it is explicitly not a retail quote or forecast.

## Interaction / accessibility

- Chart data points have keyboard focus and accessible labels; hover/focus tooltips show both series.
- Range sliders recalculate illustrative payments. Mobile navigation has an expanded state. The reading bar and content reveals are progressive enhancements.
- Reduced-motion preferences are respected. No remote charting library is required; the visual is SVG.
- Google Fonts are loaded remotely; system fallbacks are present.

## Data note (verify before republishing)

The annual values in `data.js` and `assets/annual-yields.csv` were calculated from the linked FRED graph CSV endpoints and rounded to three decimals. The US series contains about 249–251 trading-day observations per year; the UK series contains 12 monthly observations per calendar year. The local CSV export is included for reproducibility.
