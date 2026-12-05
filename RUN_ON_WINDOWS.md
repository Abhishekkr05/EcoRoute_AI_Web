# Run EcoRoute AI in VS Code on Windows

After starting the server, open [Live Delhi NCR](http://127.0.0.1:8000/site/live.html) for real road alternatives and hourly pollution forecasts. See the [live routing setup](README.md#live-delhi-ncr-routing) to enable traffic-aware ETAs.

## 1. Install the tools

Install 64-bit Python **3.12** and Visual Studio Code. In VS Code, open **Extensions** and install **Python** by Microsoft. The project uses one FastAPI server for the website and API. It needs Python packages and has no separate frontend installation.

## 2. Download and open the project

1. Extract `EcoRoute_AI_Web.zip` using Windows **Extract All**.
2. In VS Code, choose **File → Open Folder**.
3. Select the extracted **EcoRoute_AI_Web** folder containing `app.py`, `requirements.txt`, and `web`.
4. Choose **Terminal → New Terminal**. Select **PowerShell** as the terminal profile if needed.
5. Run `Get-ChildItem app.py, requirements.txt` to confirm that both files are in the folder.

## 3. Create the Python environment

Run these commands from the VS Code PowerShell terminal.

```powershell
py -3.12 --version
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Internet access is needed for installation. If the `py` launcher is missing, run `python --version`. If that prints Python 3.12, use `python -m venv .venv` for the second command. The commands below call the virtual environment directly, so PowerShell activation and execution policy changes are unnecessary.

Press **Ctrl+Shift+P**, choose **Python: Select Interpreter**, and select the interpreter inside `.venv`. If it does not appear, choose **Enter interpreter path** and select `.venv\Scripts\python.exe`.

## 4. Start the server and open the website

```powershell
.\.venv\Scripts\python.exe -m uvicorn app:api --host 127.0.0.1 --port 8000
```

Keep the terminal running. Open [http://127.0.0.1:8000](http://127.0.0.1:8000) in a browser. The website loads first. [API documentation](http://127.0.0.1:8000/docs) is optional and uses Swagger assets served from a CDN. The website itself works offline after installation. Stop the server with **Ctrl+C**.

## 5. Demonstrate the four objectives

| Member | Website page | Steps | What to explain |
| --- | --- | --- | --- |
| 1 | Forecast | Select Sanctuary and 24 hours. Click **Update results**. Open **Hourly predictions** and scroll to **One-hour model evaluation**. | The two XGBoost models, hourly forecasts, and why the benchmark is one hour ahead. |
| 2 | Data integration | Choose +1 h, Petrol car, and Green Belt. Click **Update results**. Compare corridors, stations, and segment values. | How interpolation, traffic speed, and distance drive the exposure calculation. |
| 3 | Route optimizer | Keep North Hub → South Hub at +1 h and Petrol car. Set extra time to 40% and extra distance to 15%. Click **Update results**. Then set extra distance to 0% and update again. | The green belt is feasible in the first run. A zero-distance allowance rules it out. |
| 4 | Recommendations | Use the original 40% and 15% limits. Compare the four profile cards. Set Travel time and Tailpipe CO₂ to 0, and PM2.5 exposure to 100. Click **Update results**. Then set Travel time to 100 and the other two sliders to 0. | The first preference selects the green belt. The second selects the expressway. Clicking a profile highlights its route on the map. |

For the default petrol trip, the fastest path takes about **19.93 min** and **24.87 km**. The cleaner feasible path takes **26.72 min** and **27.36 km** and lowers estimated PM2.5 exposure by **40.66%**. The cleaner path has higher modeled tailpipe CO₂ in this scenario.

## 6. Run the tests or regenerate the demo

Open a second VS Code PowerShell terminal in the same project folder.

```powershell
.\.venv\Scripts\python.exe -m unittest -v
```

Expect **Ran 28 tests** and **OK**. The included pretrained models are used on the first run. To rebuild the demonstration, stop the server and run:

```powershell
.\.venv\Scripts\python.exe run_pipeline.py
```

This regenerates the synthetic data, model JSON files, benchmark metrics, and demo output in `artifacts`. Restart the server after retraining.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| Python is missing or the version is different | Install Python 3.12 and reopen VS Code so the terminal can find it. |
| Error loading a DLL during XGBoost import | Install Microsoft's current x64 Visual C++ Redistributable, then reopen the terminal. |
| Cannot import `app` | Open the folder that contains `app.py` and run the server command from that folder. |
| Port 8000 is already in use | Change the server command to `--port 8001` and open port 8001 in the browser. |
| Website opened with `file://` or VS Code Live Server | Open the FastAPI address shown in step 4. The pages load data from that same server. |
| Missing models | Run the pipeline as shown in step 6, then restart the server. |
| Input error with priority sliders | Set at least one slider above zero. The three values can sum to any positive number. |

For macOS or Linux, use `python3.12 -m venv .venv` and replace the Windows executable path with `.venv/bin/python` in the commands.

EcoRoute uses a fixed demonstration graph and simulated historical air quality, weather, and traffic. Use the site for coursework and demonstrations.
