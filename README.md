# StockPilot

Forecast one weekly total for units sold across all items and stores.

![StockPilot dashboard showing the next-week sales forecast and weekly actuals](docs/stockpilot-dashboard.jpg)

## Run locally

Install **Node.js 20.9+ with npm** and **Python 3.11–3.14**. Windows setup installs a checksum-verified portable Redis queue server in the project. On macOS, install the trainer and queue dependencies with `brew install libomp valkey`. On Linux, install Valkey or Redis 6.2 or later (for example, `sudo apt install redis-server` on Ubuntu 24.04). Download and extract the StockPilot local release, or clone the repository. Open a terminal in the folder containing this README and run:

```sh
npm run setup
npm run dev
```

Open the [StockPilot forecast](http://127.0.0.1:3000/forecast). Use its sidebar to import sales, evaluate a forecast or reopen a saved project. Setup creates a Python environment in `.venv` and installs the JavaScript and CPU forecasting dependencies. Setup needs internet access. Importing, training, reopening a project and forecasting work offline after installation. To run a production build locally, use `npm run build` followed by `npm start`.

From a repository checkout, run `python scripts/package_forecast.py` to create the distributable source archive at `dist/stockpilot-local.zip`.

## Bring your sales history

Import a CSV with at least eight consecutive completed weeks. Each week starts on a Monday. The required columns are `week` and `units_sold`. Use whole, nonnegative units and enter 0 for a confirmed zero-sales week. Optional `item` and `store` columns let you provide multiple distinct rows per week. StockPilot combines every row into the recorded weekly total. The upload limit is 1 MiB.

Download the [CSV template](forecast_app/public/weekly-sales-template.csv) or try the [pooled historical sales](forecast_app/public/pooled-stockout-history.csv) from the Visuelle 2.0 launch cohort.

## Read the forecast

The Forecast page compares recorded weekly totals with one-week predictions and shows the estimate for the week after the latest observation. Each prediction uses only sales available before that week. StockPilot compares last week's sales, a recent trend, and a normalized store trend using up to eight earlier weeks with matching store coverage. It starts with last week's sales until two comparable predictions can be scored. By default **Evaluation** shows the most recent four completed weeks and their average forecast miss in units. Open **Saved projects** to revisit a run.

Include a store identifier to enable store normalization. The normalized trend blends a store's recent percentage change with the median change across stores that reported in both prior weeks. Stores with fewer than four observed weeks, or without a prior-week comparison, rely more on the shared change. Forecasts cover stores that reported in the latest week. Missing rows stay missing and weeks with changing store coverage are excluded from error scoring.

## Where your data lives

The Next.js server listens on the loopback interface. Your browser sends the CSV to the Python worker on that same computer. Queued inputs stay in the local data folder until processing finishes. Each total-sales project holds its store-week sales history and forecast results. Recent queue entries also retain the forecast snapshot for that particular run. You can reopen saved projects after restarting. The release starts with an empty project list and includes a CSV template and a historical sales sample.

| Operating system | Default project folder |
| --- | --- |
| Windows | `%LOCALAPPDATA%\StockPilot\forecasts` |
| macOS | `~/Library/Application Support/StockPilot/forecasts` |
| Linux | `$XDG_DATA_HOME/stockpilot/forecasts`, or `~/.local/share/stockpilot/forecasts` |

Set `STOCKPILOT_DATA_DIR` before starting the app to choose another folder. Back up that folder to keep your projects. Delete a project's folder to remove its saved history, model and forecasts, then refresh the browser.

The local launcher starts an authenticated BullMQ broker bound to loopback and persists its queue under the forecast folder. You can use an existing local Redis 6.2+ or Valkey instance by setting `STOCKPILOT_REDIS_URL`. Configure persistence and the `noeviction` policy on an external broker to retain waiting jobs across restarts.

Historical data reference by Skenderi, Joppi, Denitto, Scarpa and Cristani (CVPR Workshops, 2022). [The Visuelle 2.0 Benchmark](https://humaticslab.github.io/forecasting/visuelle)
