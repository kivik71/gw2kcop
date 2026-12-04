# gw2kcop
(gw 2k COP)

**Parsers for (Polish) bank and broker exports to a common transactions CSV**

> Status: early development. `config`, `prepare`, `anonymize` (CSV), `transactions import` / `opening`, `fx` and `prices` work; more export formats are planned.

## What it does
`gw2kcop` reads the files you download from your bank or broker and turns them into one
consistent `transactions.csv`, plus daily FX rates (NBP) and closing prices.
Everything runs **locally**. The tool never logs in to a bank, never scrapes websites and
never stores passwords.

| Command | Purpose |
|---|---|
| `gw2kcop config init` | create the configuration file (paths, time zone) |
| `gw2kcop prepare RRRR-MM` | create export folders for a month: `RRRR-MM/<account_id>/` (`--start` for full histories) |
| `gw2kcop transactions import RRRR-MM` | parse a month's exports, deduplicate, append new rows to `transactions.csv` (`--dry-run` to check only) |
| `gw2kcop transactions opening` | add manual opening balances (`opening_balances.csv`) and share splits (`splits.csv`) |
| `gw2kcop fx` | download NBP table A average rates (api.nbp.pl, no key) into `fx_rates.csv` (columns `date,base_currency,currency,rate,source,table`; NBP rows have base PLN, other sources can be added later): every foreign currency in `transactions.csv`, from the day after the last known rate to today (`--currencies`, `--from`, `--to`, `--dry-run`) |
| `gw2kcop prices download` | download daily closing prices from Yahoo into `prices.csv` (optional: `pip install yfinance`) for instruments with `price_source=yahoo` (`--tickers`, `--from`, `--to`, `--dry-run`) |
| `gw2kcop prices import FILE --ticker T` | add a fund's price history exported by hand (BAMOSZ CSV) to `prices.csv` (`--dry-run`) |
| `gw2kcop anonymize PATH` | make an anonymized sample from a real CSV export (`--check` to scan a sample) |

## Quick start
```
gw2kcop config init      # creates the config file; prints where it is
gw2kcop config show      # check paths and time zone
gw2kcop prepare 2026-11  # one folder per active account in accounts.csv
# put each export in its account folder, then:
gw2kcop transactions import 2026-11 --dry-run   # check, write nothing
gw2kcop transactions import 2026-11             # import; done files move to _zaimportowane/
```
Instruments are matched through `<data>/instrument_aliases.csv` (`institution,alias,ticker`);
an unknown alias stops that file and the command prints the lines to add.
Times: each transaction keeps `timestamp_utc` when the export has a time, and a local
`date` in the configured `timezone` (default `Europe/Warsaw`), used for monthly reports.

## Anonymizer
`gw2kcop anonymize ~/Finanse/Eksporty/2026-11/ANN-BROKER-PLN --rows 20` writes a copy of each
`.csv` export to `paths.samples` with:
- the same encoding, BOM, delimiter, quoting, line endings and number formats;
- amounts multiplied by one random factor per file (0.30-3.00; balances stay consistent),
  quantity columns kept;
- account numbers replaced by stable pseudonyms that keep their layout and never have a valid
  checksum; PESEL, NIP, card numbers, e-mails and phone numbers replaced by tags;
- your own terms (names, employer, broker account ids) from `terms.txt` and the
  `export_identifier` column of `accounts.csv` replaced everywhere;
- ISINs, tickers, dates, ids and operation keywords kept, so parsers still work on the sample.

The secret mapping (`mapping.json`, mode 600) stays in `paths.anonymizer`. The run ends with a
report: lines marked `?` need your eyes, lines marked `!` mean the sample is not safe yet.
Numbers inside free text (e.g. `25 x 174.88`) are not scaled. Always read a sample before sharing it.

## Supported formats (planned)
Simple CSV exports are described by one TOML file each in
`src/gw2kcop/transactions/parsers/<country>/<institution>/<export>.toml` and read by a generic engine.
Complex formats get Python code.

| Institution | Export | Approach |
|---|---|---|
| mBank eMakler / mDM | transaction and cash history (CSV; a cash file in another currency than the account's needs the code in its name, e.g. `... usd 2026.csv`); valuation history planned; a gap between one row's closing balance and the next row's opening balance (an operation missing from the export) is reported as a WARNING | TOML, **works** |
| Erste Brokerage (PL) | trade report and cash history (CSV); securities history and holdings report are not needed | TOML, **works** on synthetic data (WSE sales, dividends, deposits; buys not sampled yet) |
| Bossa | `financeHistory.csv` (trades, deposits, dividends; `hisPW.csv` is not needed) | TOML, **works** on synthetic data |
| PPK ING | transaction history (CSV, English portal; one file per selected period, overlaps are deduplicated) | code, **works** on synthetic data (see PPK below) |
| XTB | account statement (XLSX), or the multi-account ZIP dropped into the month folder, a folder of its own such as `OWNA-XTB/`, or the account's own folder (each statement goes to the account whose `export_identifier` is its account number; in an account's folder every statement must belong to that account) | code, **works** (no sales yet; a purchase in another currency than the account's, e.g. a GBP ETF bought from a PLN account, keeps the price in the instrument's currency from `instruments.csv` and the amount paid by the account, conversion cost included) |
| PPK Nationale-Nederlanden | transaction history (XLS, needs `xlrd`) | code, **works** on synthetic data (see PPK below) |

### PPK
A PPK account holds fund units, never cash. Each payment becomes two rows with one `group_id`:
`ppk_employee`, `ppk_employer` or `ppk_state` with `+amount` (who paid in), and `buy` with `-amount`,
the units and the unit price (ING gives no price: amount / units). A fund switch (NN) is two
`fund_switch` rows: the old fund with negative units and `+amount`, the new one with positive units
and `-amount`. Rows carry the valuation date. The account's cash therefore stays 0, and a report can
tell your own payments (`ppk_employee`) from the employer's and the state's. The fund name in the file
is mapped to a ticker through `instrument_aliases.csv` (institution `nn` or `ing`); the PPK account
number (NN) or participant number (ING) is checked against `export_identifier`. Types not seen in a
sample yet (withdrawals, transfers, additional payments) stop the file. A national fund code in the
`isin` column of `instruments.csv` (e.g. NN funds) is not copied as an ISIN. An ING "PPK Rebalance" row
(no amount; the new fund and its units) becomes two `fund_switch` rows with amount 0 when exactly one
other fund was held before it (all its units out, the new units in); it is skipped when it only restates
the units of the same fund. Anything else stops the file.

## Opening balances
Positions bought before the history an export can show (and cash at the start) go into
`<data>/opening_balances.csv`, one row each, and are added with
`gw2kcop transactions opening` (`--dry-run` checks only). See
`src/gw2kcop/transactions/opening.py` for the columns. Rows get type `opening_balance`:
a position has its quantity at average cost and amount 0; a cash row has only the amount.

## Share splits
Broker exports do not always show a split, so it goes into `<data>/splits.csv`
(`date,instrument,old_units,new_units,note`; `date` = ex-date, e.g. `1,80` for 1 unit -> 80).
`gw2kcop transactions opening` adds one `split` row per account that held the instrument
before the ex-date: `quantity` = extra units, amount 0, no price, so the cost stays the same.
Run it after the imports. If older history is imported later, rebuild `transactions.csv`.
`prices download` multiplies Yahoo's split-adjusted closes before an ex-date back by the
ratio, so prices match the units held on each day.

## Prices
`<data>/prices.csv` has the columns `date,ticker,price,currency,source`; `date` is the real
date of the price, and a report uses the last price on or before its day.
- `prices download` uses `source_symbol` from `instruments.csv` (e.g. `PKN.WA`, `EUNL.DE`).
  It goes through the third-party `yfinance` package: an unofficial interface to Yahoo, for
  personal use only, which can stop working without notice. Closes are not adjusted for
  dividends; LSE prices in pence are stored in GBP.
- `prices import` reads a fund price history you downloaded yourself from BAMOSZ
  (www.bamosz.hu). The file has no ISIN, so `--ticker` names the fund. The tool never
  fetches that site.
- A price already in the file with a different value stops the run; nothing is written.

## Install (development)
Requires Python 3.11 or newer.

```
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
python -m pip install --require-hashes -r requirements-dev.lock
python -m pip install --no-deps --no-build-isolation -e .
pre-commit install                   # needs pre-commit installed separately, e.g. via pipx
python -m pytest
```

## Data safety
- Never commit real exports. `.gitignore` blocks data files by default, and a data guard
  (`tools/data_guard.py`) runs as a pre-commit hook and in CI.
- Test fixtures in `tests/fixtures/` are synthetic and marked `SYNTHETIC`.
- See [SECURITY.md](SECURITY.md).

## Licence
MIT, see [LICENSE](LICENSE).
