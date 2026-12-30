# estate-prices
A phone web app that shows recent condo and landed home sales around you as you walk, or for any place you look up. It covers Kuala Lumpur now. Singapore private homes are supported by the builder and need a free URA access key.

- `docs/` is the app, served by GitHub Pages. Location needs https.
- `pip install pyarrow && python3 build/build_data.py` refreshes `docs/data` with the last 36 months. See the top of that file for the Singapore key.
- To try it locally: `python3 -m http.server -d docs`, then open http://localhost:8000.

Prices are recorded sales, not asking prices. Places that cannot be put on the map with confidence are left out.

## Sources

- Kuala Lumpur sales: Open Sales Data, National Property Information Centre (NAPIC), JPPH, Ministry of Finance Malaysia.
- Map positions: Overture Maps Foundation and OpenStreetMap contributors. The position data in `docs/data` is under the ODbL.
- Scheme name rules, `build/kl_names.json` and condo positions: [klpriceskyline](https://github.com/likrentai/klpriceskyline) by Lik Ren Tai (code under MIT, see `build/LICENSE-klpriceskyline.txt`).
