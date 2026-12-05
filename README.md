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

The forecasting benchmark uses 3,500 held-out synthetic hours for one-hour predictions with target-hour weather supplied. The multi-hour demo recursively uses prior predictions. The capstone demonstration pages use simulated environmental and traffic data and a small fixed network.

## Live Delhi NCR routing

Run the FastAPI server and open [Live Delhi NCR](http://127.0.0.1:8000/site/live.html). Choose landmarks or enter coordinates, set the maximum time and distance detours, and select **Compare routes**. Each comparison requests routes for a trip departing now. The API is `POST /api/v1/live/routes` in [Swagger](http://127.0.0.1:8000/docs). The supported coordinates fall inside an approximate Delhi NCR bounding rectangle (27.0–30.4° N, 75.7–79.1° E).

The keyless default uses the public OSRM server and its OpenStreetMap driving profile. For live traffic-aware travel times, set `TOMTOM_API_KEY` in the server environment before starting it. In Windows PowerShell, enter the key for the current terminal and then run the server.

```powershell
$env:TOMTOM_API_KEY = "YOUR_TOMTOM_KEY"
.\.venv\Scripts\python.exe -m uvicorn app:api --host 127.0.0.1 --port 8000
```

The public OSRM server is intended for testing. For heavier use, set `ECOROUTE_OSRM_URL` to a hosted OSRM instance or configure TomTom. Route coordinates go to the selected routing service. Approximate route-corridor grid points go to Open-Meteo. The map loads OpenStreetMap tiles.

### How forecasts affect routing

- [CAMS global via Open-Meteo](https://open-meteo.com/en/docs/air-quality-api) provides hourly PM2.5, PM10 and 550 nm aerosol optical depth (AOD). CAMS assimilates [VIIRS satellite AOD observations](https://atmosphere.copernicus.eu/viirs-aod-observations-assimilated-cams). It supplies an hourly model field at about 45 km over Delhi, so the rankings can miss pollution differences between nearby streets.
- The [ECMWF IFS weather forecast](https://open-meteo.com/en/docs/ecmwf-api) provides hourly planetary boundary layer height in metres. For each sampled grid point, the planner computes `AOD / max(PBL height, 100 m)`. The median ratio of CAMS PM2.5 to that proxy across at least six valid prior hourly pairs scales the proxy to PM2.5 units. A 75% CAMS and 25% scaled-proxy blend limits the adjustment to ±12.5%. Missing AOD, PBL or sufficient history leaves the baseline PM2.5 in use for that part of the trip. PM10 remains the unadjusted CAMS forecast.
- The planner allocates travel time along the geometry in proportion to distance and sums `PM2.5 × minutes` over the forecast hours encountered. It compares the routing service's alternatives and minimizes that exposure inside the detour limits relative to the fastest candidate. The route table reports the share of trip time that used the AOD/PBL adjustment. Tailpipe CO₂ uses the existing vehicle factors and route distance.
- The AOD/PBL blend is experimental. Its accuracy and whether it improves on the baseline require backtesting against independent Delhi NCR ground monitors. The live planner uses these provider forecasts directly. The XGBoost demo continues to use its synthetic training data.
