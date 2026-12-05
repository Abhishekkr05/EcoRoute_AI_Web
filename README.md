# EcoRoute AI | Local capstone website

EcoRoute compares trips using time, distance, estimated particulate exposure, and estimated vehicle tailpipe CO₂. The five-page website covers the first four objectives in the supplied capstone proposal. Open [RUN_ON_WINDOWS.md](RUN_ON_WINDOWS.md) for the VS Code instructions. The [team report](reports/EcoRoute_Team_Report.pdf) and the four individual reports provide the methodology, results, handoffs, and presentation steps.

## Four-member team

| Member | Proposal objective | Code and website |
| --- | --- | --- |
| 1 | 01 · Forecast hourly PM2.5 and PM10 using XGBoost | `forecast.py`, trained artifacts, `web/forecast.html` |
| 2 | 02 · Combine air quality, weather, traffic, distance, and time | `routing.py`, station and corridor endpoints, `web/integration.html` |
| 3 | 03 · Minimize PM2.5 exposure within practical travel time and distance | `recommendations.py` path search and constraints, `web/optimizer.html` |
| 4 | 04 · Provide four route profiles and rank routes by user-selected priorities | `recommendations.py` ranking, `app.py`, `web/recommend.html`, website integration |

## Data flow

`forecast.py` predicts particles from synthetic hourly history and the supplied scenario weather. The data fusion code in `routing.py` scales those forecasts at five simulated stations. It combines inverse-distance-weighted weather and particle values with the road type, simulated traffic speed, estimated road distance, and travel time. The resulting graph has 19 nodes and 48 directed edges. All edges evaluate the same selected forecast hour. The road geometry is illustrative.

The optimizer enumerates simple routes on the fixed graph. The fastest route sets both budgets. For instance, a 40% time tolerance caps travel at 1.4 times the fastest route's time. A 15% distance tolerance caps distance at 1.15 times the distance of that same fastest route. Objective 03 takes the feasible route with the lowest PM2.5 exposure. The frontier shows feasible alternatives that cannot improve one of time or exposure without worsening the other.

Objective 04 uses the same feasible set. Fastest, Low Pollution, and Low Emission minimize their respective costs. Balanced uses equal weights on time, exposure, and CO₂. The preferred route uses the user's three slider values as relative weights. Each metric is scaled independently from 0 to 1 over the feasible set. A constant metric contributes zero, as with EV tailpipe CO₂. Ties favor lower travel time, then exposure, CO₂, and distance. Different profiles can return the same path.

## Verification and operation

- `python -m unittest -v` runs 28 tests against the model, graph, constraints, recommendation weights, API, and website files.
- `python run_pipeline.py` regenerates the 17,520 historical simulation rows, two XGBoost models, evaluation JSON, and demo results.
- `python -m uvicorn app:api --host 127.0.0.1 --port 8000` serves the site and API together.
- At `/docs`, the additional endpoints for the new pages are `POST /api/v1/optimize/constrained` and `POST /api/v1/recommendations`. The older three-objective API endpoints remain available.

The forecasting benchmark uses 3,500 held-out synthetic hours for one-hour predictions with target-hour weather supplied. The multi-hour demo recursively uses prior predictions. The website uses simulated environmental and traffic data and a small fixed demo network. It has no live metropolitan routing, cloud deployment, authentication, or production-scale path search.
