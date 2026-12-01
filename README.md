<p align="center">
  <img src="assets/icon.png" width="128" alt="CacaoX app icon">
</p>

# CacaoX

**Inventory intelligence for food and ingredient operations: from a raw ERP export to a daily transfer plan in one command.**

CacaoX turns the spreadsheets your planning team already exports every morning into a fast, presentation-ready dashboard. You can see where stock is short, where capital is tied up, and which pallets should move from the external warehouses to the plant today. No servers, no licences, no BI project.

> **All data in this repository is fictional.** Materials, quantities, prices, batches, warehouse positions and saturation history are generated from a fixed random seed by [`generate_sample_data.py`](generate_sample_data.py). Any resemblance to a real company's inventory is coincidental. CacaoX is not affiliated with or endorsed by any company.

## Why CacaoX

- **Zero stock-outs.** Every material's cover is measured against real demand. A daily plan brings 3-day demand first, then safety stock, then a strategic fill of the free trips.
- **Lower logistics cost.** Free trips are filled before a paid extra is called, and each load names its best source warehouse. Batches are picked first-expired, first-out (FEFO).
- **Capital visibility.** Overstock and idle stock are valued in money, so you can see the working capital that is sitting on the floor.
- **A memory your ERP export doesn't have.** Every import is archived in a local SQLite database. Daily KPIs, per-material snapshots and position saturation build up into a history that you can audit, compare and query.
- **Runs anywhere.** One Python script, one HTML file. Open it in a browser, email it, or put it on a shared drive.

## What you get

| View | Answers |
|---|---|
| **Overview** | How healthy is the stock today? KPI cards, stock-quality mix, capital at risk, Pareto, saturation trend and a "what to do now" list. |
| **Stock Health** | Which materials will run out (< 1 week of cover), and which are overstocked (> 12 weeks)? |
| **Availability** | Which materials are closest to the target cover? |
| **Demand** | What is consumed the most? |
| **Transfer** | What do we move today? Ready-to-go waves (2 free trips + paid extras), safety-stock status, rupture risks and the dedicated/shared position map. |
| **Slow Movers** | What has been idle for more than 60 days? |
| **Database** | What is in the history? Table row counts, snapshot history, a table browser and a SELECT-only query box. |

All tables are searchable and sortable.

## Quick start

```bash
pip install -r requirements.txt

python generate_sample_data.py                  # create the fictional workbooks
python update_dashboard.py --as-of 2026-11-17   # archive, calculate and rebuild index.html
```

Then open `index.html`. Use `--dry-run` to print the calculation summary without writing anything.

## Local history (SQLite)

Each run stores its results in `data/cacaox.db`. The file is git-ignored and uses only Python's built-in `sqlite3`.

| Table | Content |
|---|---|
| `imports` | One row per workbook, with its SHA-256. Re-importing the same file is detected and skipped. |
| `sheet_rows` | Every row of every sheet as JSON. You can rebuild or audit any past day. |
| `kpi_snapshots` | Calculated KPIs per day. The run prints the change from the previous stored day. |
| `material_snapshots` | Stock, cover, status and value per material per day. |
| `saturation_history` | Shared and dedicated position saturation, merged from the workbook and from every run. The trend chart keeps growing even when the sheet history is trimmed. |

Open the **Database** tab to explore it. To browse rows and run queries live, serve the page locally:

```bash
python serve_dashboard.py      # http://127.0.0.1:8765, read-only, SELECT only, max 200 rows
```

Opened straight from disk, the tab shows the snapshot summary embedded in the page.

Options: `--db path/to/file.db` to choose the file, `--no-db` to skip the database. If the database fails, the dashboard is still updated.

Example: how did a material's cover change over time?

```sql
SELECT as_of, total_kg, weeks_cover, status
FROM material_snapshots WHERE material = '1141' ORDER BY as_of;
```

## Using your own data

1. Export your data into two workbooks with the same layout as the samples. Keep your real files in `data/`, which is git-ignored.
2. Run:
   ```bash
   python update_dashboard.py --xlsx data/YourStock.xlsx --sat-xlsx data/YourPositions.xlsx
   ```
3. Tune the business rules in section 1 of `update_dashboard.py`: cover thresholds, demand window, safety stock per material, trip capacity, exclusions and storage-location names.

**`Stock Control.xlsx`** sheets

| Sheet | Columns used |
|---|---|
| `In Stock - DC` (positional) | Material · Description · Batch · Special Stock · Storage Location · Storage Type · Storage Bin · GR Date · Stock Category · Available stock · Total Stock · Number of quants · Last movement · Time · Base unit · Expiry date |
| `In Stock - Externals` | Material · Material Description · Storage Location · Batch · Base Unit of Measure · Unrestricted · Transit and Transfer · In Quality Insp. · Restricted-Use Stock · Blocked · Returns · Value Unrestricted · Val. in Trans./Tfr · Value in QualInsp. · Value Restricted · Value BlockedStock |
| `Usage Material` | Material · Material Description · Requirements Date · Difference Quantity · Item Deleted · Phantom Item |

**`Position Saturation.xlsx`** (first sheet): `PROD/END | Total | Occupied | Free | Turnover` rows for shared areas, one row per dedicated material and a `Blocked` row. It also has `Shared saturation` / `Dedicated saturation` summary rows and a `Date | Shared saturation | Dedicated saturation` history in columns G–I.

## Project files

| File | Purpose |
|---|---|
| `index.html` | The dashboard. No build step, no server. |
| `update_dashboard.py` | Reads the workbooks, recalculates everything and rewrites `index.html`. |
| `store.py` | Local SQLite history (imports, raw rows, daily snapshots, saturation). |
| `serve_dashboard.py` | Local read-only server for the dashboard and its Database tab. |
| `generate_sample_data.py` | Builds the fictional workbooks in `sample_data/`. |

## Safeguards

- Finished goods (codes with letters or `-`), melted/tank materials and explicitly excluded codes are filtered out everywhere. The script stops if one appears in the output.
- The HTML is written atomically, and the previous version is kept as `index.html.bak` (set `BACKUP = False` to disable).
- The page loads [Chart.js](https://www.chartjs.org/) and [three.js](https://threejs.org/) (both MIT) from CDNs, and the Anton and Inter fonts (SIL OFL) from Google Fonts. It needs an internet connection the first time.

## License

[MIT](LICENSE)
