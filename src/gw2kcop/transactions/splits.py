"""Share splits: ``<data>/splits.csv`` -> ``split`` rows in ``transactions.csv``.

Broker exports do not always show a split, so the owner writes one row per split, taken
from the issuer's notice:

    date,instrument,old_units,new_units,note
    2026-10-27,ETR:TEST,1,80,issuer notice 2026-09-25

- ``date`` is the ex-date (effective date): trades on that day are already in new units.
- ``old_units`` -> ``new_units`` is the ratio: 1 -> 80 means one unit became 80 units;
  a reverse split is e.g. 10 -> 1.

For every account that holds ``instrument`` before ``date`` (sum of quantities of all
earlier rows), one row of type ``split`` is added: ``quantity`` = the extra units
(held x new_units / old_units - held, negative for a reverse split), no price, amount 0.
The cost of the position does not change, so the average cost per unit follows the ratio.

Key ``<institution>|<account_id>|split:<ticker>:<date>``: running again adds nothing. The
held quantity is taken when the row is first added; if older history is imported later,
rebuild transactions.csv so the split row is computed again.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from gw2kcop.accounts import Account
from gw2kcop.io.text import read_text
from gw2kcop.transactions.master import Transaction, format_decimal
from gw2kcop.transactions.reference import Reference

FILE_NAME = "splits.csv"
COLUMNS = ("date", "instrument", "old_units", "new_units", "note")


class SplitsError(ValueError):
    """splits.csv has problems; ``errors`` lists all of them."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("\n".join(errors))


@dataclass(frozen=True)
class Split:
    date: date
    instrument: str
    old_units: Decimal
    new_units: Decimal
    note: str


def _units(text: str, where: str, name: str, errors: list[str]) -> Decimal | None:
    try:
        value = Decimal(text)
    except InvalidOperation:
        value = None
    if value is None or not value.is_finite() or value <= 0:
        errors.append(f"{where}: {name} {text!r} must be a number > 0 (dot as decimal separator)")
        return None
    return value


def read_splits(path: Path, reference: Reference) -> list[Split]:
    """Read and check every row; raise ``SplitsError`` listing all problems."""
    reader = csv.DictReader(io.StringIO(read_text(path).text, newline=""))
    header = tuple(h.strip() for h in reader.fieldnames or ())
    if header != COLUMNS:
        raise SplitsError([f"{path.name}: header must be {','.join(COLUMNS)}"])
    errors: list[str] = []
    out: list[Split] = []
    for row in reader:
        where = f"{path.name}:{reader.line_num}"
        if None in row:
            errors.append(f"{where}: too many values; a value with a comma must be in double quotes")
            continue
        r = {k.strip(): (v or "").strip() for k, v in row.items()}
        if not any(r.values()):
            continue
        before = len(errors)
        try:
            day = date.fromisoformat(r["date"])
        except ValueError:
            errors.append(f"{where}: date {r['date']!r} must be YYYY-MM-DD")
            day = None
        if r["instrument"] not in reference.tickers:
            errors.append(f"{where}: instrument {r['instrument']!r} is not a ticker in instruments.csv")
        old = _units(r["old_units"], where, "old_units", errors)
        new = _units(r["new_units"], where, "new_units", errors)
        if old is not None and new is not None and old == new:
            errors.append(f"{where}: old_units and new_units are equal: not a split")
        if len(errors) > before:
            continue
        out.append(Split(day, r["instrument"], old, new, r["note"]))
    if errors:
        raise SplitsError(errors)
    return out


def _decimal(text: str) -> Decimal:
    return Decimal(text) if text else Decimal(0)


def split_rows(splits: list[Split], master_rows: list[dict[str, str]], accounts: list[Account],
               reference: Reference) -> list[Transaction]:
    """One ``split`` transaction per account holding the instrument before the ex-date.

    Splits are applied oldest first, so a second split of the same instrument sees the
    units added by the first one.
    """
    by_id = {a.account_id: a for a in accounts}
    rows = list(master_rows)
    out: list[Transaction] = []
    for s in sorted(splits, key=lambda s: (s.date, s.instrument)):
        held: dict[str, Decimal] = {}
        for row in rows:
            if row["instrument"] == s.instrument and row["date"] < s.date.isoformat():
                held[row["account_id"]] = held.get(row["account_id"], Decimal(0)) + _decimal(row["quantity"])
        for account_id, qty in sorted(held.items()):
            if qty <= 0:
                continue
            extra = qty * s.new_units / s.old_units - qty
            account = by_id.get(account_id)
            if account is None:
                message = f"{FILE_NAME}: account {account_id!r} holds {s.instrument} but is not in accounts.csv"
                raise SplitsError([message])
            ratio = f"{format_decimal(s.old_units)}:{format_decimal(s.new_units)}"
            tx = Transaction(
                date=s.date, account_id=account_id, institution=account.institution,
                type="split", instrument=s.instrument, isin=reference.isin_of(s.instrument),
                quantity=extra, amount=Decimal(0), currency=account.currency,
                description=f"split {ratio}" + (f": {s.note}" if s.note else ""),
                source_id=f"split:{s.instrument}:{s.date.isoformat()}",
            )
            out.append(tx)
            rows.append({"instrument": s.instrument, "date": s.date.isoformat(),
                         "account_id": account_id, "quantity": str(extra)})
    return out
