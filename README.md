# BSE index history

Daily closing values of five BSE indices, from 1 Jan 2000 (or the index's first published day) to the latest trading day. Updated automatically every weekday evening from BSE's public index archive.

| File | Index | History from |
|---|---|---|
| `data/BSE500.csv` | BSE 500 | 2000 |
| `data/BSE100.csv` | BSE 100 | 2000 |
| `data/BSE150MIDCAP.csv` | BSE 150 MidCap | about 2005 |
| `data/BSE250SMALLCAP.csv` | BSE 250 SmallCap | about 2005 |
| `data/BSEFINSERV.csv` | BSE Financial Services | Sep 2020 |

Each file has two columns: `date` (YYYY-MM-DD) and `close`. These are price indices; dividends are not included.

`data/status.json` records each run: rows, first and last date, days added and any error.

## How it runs

`.github/workflows/update.yml` runs `fetch_indices.py` at 7:00 pm IST Monday to Friday, retries at 9:00 am the next morning, and commits any new days. Each run re-fetches the last 20 days, so a missed day is filled in by the next run. To download everything again, open **Actions → Update BSE indices → Run workflow** and tick *Download all history again*.

If BSE returns nothing at all, the run fails and GitHub emails the repository owner.
