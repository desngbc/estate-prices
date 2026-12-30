# estate-prices
A phone web app that shows recent HDB resale prices for the blocks around you as you walk, or for any block you look up.

- `docs/` is the app, served by GitHub Pages. Location needs https.
- `python3 build/build_data.py` refreshes `docs/data` with the last 24 months of sales. It needs only Python 3.
- To try it locally: `python3 -m http.server -d docs`, then open http://localhost:8000.

Prices are registered HDB resale prices, not asking prices. Private homes are not included.

Contains information from HDB datasets accessed from data.gov.sg under the Open Data Licence.
