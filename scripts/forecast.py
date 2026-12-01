"""Cashflow forecast from monthly totals.

Amounts are integer won. Divisions use half-up rounding, the same rule as
Math.round for positive numbers.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP


def half_up(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class MonthActual:
    year: int
    month: int
    sales: int
    purchase: int
    card: int
    bank_in: int
    bank_out: int
    card_paid: int
    vat_paid: int = 0
    bank_out_lines: tuple[tuple[str, int], ...] = ()
    bank_in_lines: tuple[tuple[str, int], ...] = ()
    # Card payments from the 25th on, i.e. the bill itself. A prepayment made
    # earlier in the month is in card_paid but not here.
    card_bill_paid: int = 0


@dataclass(frozen=True)
class PlannedSale:
    year: int
    month: int
    day: int
    supply: int
    note: str = ""

    @property
    def vat(self) -> int:
        return half_up(Decimal(self.supply) * Decimal("0.1"))

    @property
    def gross(self) -> int:
        return self.supply + self.vat


@dataclass(frozen=True)
class PlannedExpense:
    """A future payment entered as supply. Cash leaves as supply plus 10% VAT."""

    year: int
    month: int
    day: int
    supply: int
    note: str = ""

    @property
    def vat(self) -> int:
        return half_up(Decimal(self.supply) * Decimal("0.1"))

    @property
    def gross(self) -> int:
        return self.supply + self.vat


@dataclass(frozen=True)
class CardCycle:
    """Card usage known for one billing cycle, keyed by the month the bill is paid.

    The bill paid on the 25th of month M is the usage from the 6th of M-1
    through the 5th of M. `complete` means the amount is the whole cycle
    (a statement or a finished cycle); otherwise it is usage so far.
    """

    year: int
    month: int
    amount: int
    as_of: date | None = None
    complete: bool = False
    source: str = ""


# Owner's rule: the bill paid on the 25th of M covers M-1/06 through M/05.
CYCLE_START_DAY = 6
CYCLE_END_DAY = 5
CARD_PAY_DAY = 25
AVERAGE_CYCLES = 12


def billing_month(day: date) -> tuple[int, int]:
    """Month whose card bill includes a purchase made on `day`."""
    if day.day >= CYCLE_START_DAY:
        return _add_month(day.year, day.month, 1)
    return day.year, day.month


def open_bill_month(as_of: date) -> tuple[int, int]:
    """First bill month whose cycle has not ended by as_of (from the 6th, next month's)."""
    if as_of.day > CYCLE_END_DAY:
        return _add_month(as_of.year, as_of.month, 1)
    return as_of.year, as_of.month


def cycle_range(year: int, month: int) -> tuple[date, date]:
    """Usage window of the bill paid in (year, month): M-1/06 through M/05."""
    prev_year, prev_month = _add_month(year, month, -1)
    return date(prev_year, prev_month, CYCLE_START_DAY), date(year, month, CYCLE_END_DAY)


def cycle_label(year: int, month: int) -> str:
    start, end = cycle_range(year, month)
    return f"{start.month}/{start.day:02d}~{end.month}/{end.day:02d} 사용분"


# Corporate interest withholding: 14% income tax + 1.4% local income tax.
INTEREST_WITHHOLDING_RATE = Decimal("0.154")


@dataclass(frozen=True)
class TimeDeposit:
    """A time deposit whose principal left the checking account and returns at maturity.

    A known rate is 1-year simple interest. Net interest is after 15.4% withholding.
    """

    principal: int
    opened: date
    maturity: date
    note: str = "정기예금"
    rate: Decimal | None = None
    gross_interest: int = 0
    withholding: int = 0
    net_interest: int = 0


def time_deposit_interest(principal: int, rate: Decimal) -> tuple[int, int, int]:
    """1-year simple interest, then 15.4% withholding (14% + 1.4%)."""
    gross = half_up(Decimal(principal) * rate / Decimal("100"))
    tax = half_up(Decimal(gross) * INTEREST_WITHHOLDING_RATE)
    return gross, tax, gross - tax


def vat_due(year: int, month: int) -> tuple[int, int]:
    """Output VAT leaves the bank in the quarterly filing month.

    January–March is paid in April, April–June in July, July–September in
    October, and October–December in January of the next year.
    """
    if month <= 3:
        return year, 4
    if month <= 6:
        return year, 7
    if month <= 9:
        return year, 10
    return year + 1, 1


def sales_vat(sales: int) -> int:
    return half_up(Decimal(sales) * Decimal("0.1"))


def _key(year: int, month: int) -> tuple[int, int]:
    return year, month


def _add_month(year: int, month: int, step: int = 1) -> tuple[int, int]:
    index = year * 12 + (month - 1) + step
    return index // 12, index % 12 + 1


def build_forecast(
    actuals: list[MonthActual],
    as_of: date,
    cash_now: int,
    plans: list[PlannedSale],
    horizon_years: int = 3,
    expenses: list[PlannedExpense] | None = None,
    settled_vat: list[tuple[int, int]] | None = None,
    time_deposits: list[TimeDeposit] | None = None,
    card_cycles: list[CardCycle] | None = None,
    first_card_cycle: tuple[int, int] | None = None,
) -> dict:
    if not actuals:
        raise ValueError("no actual months")
    by_month = {_key(row.year, row.month): row for row in actuals}
    current = _key(as_of.year, as_of.month)
    if current not in by_month:
        raise ValueError("actuals must include the as-of month")

    days = calendar.monthrange(as_of.year, as_of.month)[1]
    month_complete = as_of.day >= days
    current_row = by_month[current]
    known = {_key(item.year, item.month): item for item in (card_cycles or [])}
    # Card bills follow the billing cycle: the bill paid on the 25th of month M
    # is the usage from M-1/06 through M/05. The forecast card amount is the
    # average of up to twelve bills before this month's (owner's rule).
    base = _average_recent_cycles(by_month, known, as_of, first_card_cycle)
    current_bill, current_source = _current_bill(by_month, known, as_of, base)
    # Every bill after this month's is that average.
    next_bill = base
    cycles = _cycle_summary(
        by_month, known, as_of, base, current_bill, current_source, next_bill, first_card_cycle
    )

    booked = _booked_plans(plans, by_month, as_of, month_complete)
    booked_expenses = _open_expenses(expenses or [], as_of, month_complete)
    vat_by_month = _vat_by_month(actuals, booked, current, month_complete)
    settled = set(settled_vat or [])
    deposits = time_deposits or []

    rows: list[dict] = []
    ordered = sorted(by_month)
    for key in ordered:
        if key > current:
            continue
        row = by_month[key]
        if key < current or month_complete:
            actual_row = _actual_row(row)
            settled_cycle = _cycle_actual(key, by_month, known, as_of)
            actual_row["card"] = settled_cycle[0] if settled_cycle else 0
            rows.append(actual_row)
            continue
        remaining_bill = max(0, current_bill - row.card_paid)
        unpaid_vat = _vat_still_due(key, vat_by_month, row.vat_paid, settled)
        plan_supply, plan_gross = _plan_amounts(booked, key, row.sales)
        expense_supply, expense_gross = _expense_amounts(booked_expenses, key)
        maturity_in, maturity_lines = _maturity_inflow(deposits, key, as_of)
        end_cash = cash_now - remaining_bill - unpaid_vat + plan_gross - expense_gross + maturity_in
        income, expense = _bank_lines(
            row.bank_in,
            row.bank_out,
            row.card_paid,
            row.vat_paid,
            row.bank_out_lines,
            row.bank_in_lines,
        )
        income.extend(_sale_lines(booked, key, row.sales))
        income.extend(maturity_lines)
        if remaining_bill:
            expense.append(
                {"name": "카드 대금", "amount": remaining_bill, "note": f"{cycle_label(*key)} · {current_source}"}
            )
        if unpaid_vat:
            expense.append({"name": "매출 부가세", "amount": unpaid_vat, "note": "납부 예정"})
        expense.extend(_expense_lines(booked_expenses, key))
        rows.append(
            {
                "year": row.year,
                "month": row.month,
                "status": "예정" if plan_supply or expense_supply or maturity_in else "진행",
                "sales": row.sales + plan_supply,
                "purchase": row.purchase + expense_supply,
                "card": current_bill,
                "bankIn": row.bank_in + plan_gross + maturity_in,
                "bankOut": row.bank_out + remaining_bill + unpaid_vat + expense_gross,
                "endCash": end_cash,
                "income": income,
                "expense": expense,
            }
        )

    if month_complete:
        rows[-1]["endCash"] = cash_now
    cash = rows[-1]["endCash"]
    bill = next_bill
    end_key = _key(as_of.year + horizon_years, 12)
    # A finished month is already an actual row. Its card bill leaves next month.
    cursor = _add_month(as_of.year, as_of.month, 1)
    guard = _key(as_of.year + horizon_years + 6, 12)
    while cursor <= guard:
        plan_supply, plan_gross = _plan_amounts(booked, cursor, already_sales=0)
        expense_supply, expense_gross = _expense_amounts(booked_expenses, cursor)
        vat = _vat_still_due(cursor, vat_by_month, 0, settled)
        maturity_in, maturity_lines = _maturity_inflow(deposits, cursor, as_of)
        bank_out = bill + vat + expense_gross
        cash = cash - bank_out + plan_gross + maturity_in
        income = _sale_lines(booked, cursor)
        income.extend(maturity_lines)
        expense: list[dict] = []
        if bill:
            expense.append({"name": "카드 대금", "amount": bill, "note": f"{cycle_label(*cursor)} · 예상"})
        if vat:
            expense.append({"name": "매출 부가세", "amount": vat, "note": "납부 예정"})
        expense.extend(_expense_lines(booked_expenses, cursor))
        rows.append(
            {
                "year": cursor[0],
                "month": cursor[1],
                "status": "예정" if plan_supply or expense_supply or maturity_in else "예상",
                "sales": plan_supply,
                "purchase": expense_supply,
                "card": bill,
                "bankIn": plan_gross + maturity_in,
                "bankOut": bank_out,
                "endCash": cash,
                "income": income,
                "expense": expense,
            }
        )
        if cursor >= end_key and cash < 0:
            break
        bill = base
        cursor = _add_month(cursor[0], cursor[1], 1)

    depletion = _depletion(rows)
    return {
        "baseExpense": base,
        "currentMonthCard": current_bill,
        "nextMonthCard": next_bill,
        "cardCycles": cycles,
        "monthComplete": month_complete,
        "depletion": depletion,
        "rows": rows,
    }


def _cycle_actual(
    key: tuple[int, int],
    by_month: dict[tuple[int, int], MonthActual],
    known: dict[tuple[int, int], CardCycle],
    as_of: date,
) -> tuple[int, str] | None:
    """Whole-cycle amount of the bill paid in `key`, once that cycle has ended.

    1. A bill already paid (an earlier month, or this month once a card
       payment on or after the 25th is in the bank) uses all card payments
       that left the bank in that month, prepayments included.
    2. A finished cycle recorded as complete (a statement or Jobis) uses that.
    3. An earlier month with no card payment falls back to the previous
       calendar month's card usage, because daily dates are not stored there.
    """
    _, end = cycle_range(*key)
    if as_of <= end:
        return None
    current = _key(as_of.year, as_of.month)
    row = by_month.get(key)
    due = key < current or (key == current and row is not None and row.card_bill_paid > 0)
    if due and row is not None and row.card_paid > 0:
        return row.card_paid, "통장 출금 실제"
    item = known.get(key)
    if item is not None and item.complete:
        return item.amount, item.source or "카드 내역"
    if key < current and row is not None:
        previous = by_month.get(_add_month(key[0], key[1], -1))
        if previous is not None:
            return previous.card, "전월 사용액(일별 자료 없음)"
    return None


def _average_recent_cycles(
    by_month: dict[tuple[int, int], MonthActual],
    known: dict[tuple[int, int], CardCycle],
    as_of: date,
    first_cycle: tuple[int, int] | None = None,
) -> int:
    """Half-up average of up to twelve bills before this month's bill.

    Owner's rule: months after the current month use the average of the last
    twelve billing cycles, the current month excluded; with fewer than twelve,
    every available cycle. Bills before `first_cycle` (the first full cycle
    after the company started) are left out. A bill whose amount is unknown is
    skipped.
    """
    amounts: list[int] = []
    cursor = _add_month(as_of.year, as_of.month, -1)
    for _ in range(AVERAGE_CYCLES):
        if cursor not in by_month or (first_cycle is not None and cursor < first_cycle):
            break
        settled = _cycle_actual(cursor, by_month, known, as_of)
        if settled is not None:
            amounts.append(settled[0])
        cursor = _add_month(cursor[0], cursor[1], -1)
    if not amounts:
        return 0
    return half_up(Decimal(sum(amounts)) / Decimal(len(amounts)))


def _current_bill(
    by_month: dict[tuple[int, int], MonthActual],
    known: dict[tuple[int, int], CardCycle],
    as_of: date,
    base: int,
) -> tuple[int, str]:
    key = _key(as_of.year, as_of.month)
    settled = _cycle_actual(key, by_month, known, as_of)
    if settled is not None:
        return settled
    item = known.get(key)
    if item is not None:
        # Owner's rule: this month's bill is the card usage actually recorded
        # for its cycle, not max(average, usage).
        return item.amount, "실제 사용액"
    return base, "예상"


def _cycle_summary(
    by_month: dict[tuple[int, int], MonthActual],
    known: dict[tuple[int, int], CardCycle],
    as_of: date,
    base: int,
    current_bill: int,
    current_source: str,
    next_bill: int,
    first_cycle: tuple[int, int] | None = None,
) -> list[dict]:
    """Billing cycles around as_of: the bills averaged (up to twelve), this month, and the next."""
    current = _key(as_of.year, as_of.month)
    out: list[dict] = []
    for step in range(-AVERAGE_CYCLES, 2):
        key = _add_month(current[0], current[1], step)
        if step < 0 and (key not in by_month or (first_cycle is not None and key < first_cycle)):
            continue
        start, end = cycle_range(*key)
        item = known.get(key)
        entry = {
            "billMonth": f"{key[0]}-{key[1]:02d}",
            "from": start.isoformat(),
            "to": end.isoformat(),
        }
        if step == 0 and current_source == "실제 사용액" and item is not None:
            _, cycle_end = cycle_range(*key)
            covered = item.as_of.isoformat() if item.as_of else ""
            whole = item.complete or (item.as_of is not None and item.as_of >= cycle_end)
            entry.update(
                {
                    "amount": item.amount,
                    "status": "실제" if whole else "실제(진행)",
                    "source": item.source or "카드 사용내역",
                    "usedSoFar": item.amount,
                    "usedAsOf": covered,
                    "usedSource": item.source,
                }
            )
            out.append(entry)
            continue
        if step < 0 or (step == 0 and current_source not in ("예상", "실제 사용액")):
            settled = _cycle_actual(key, by_month, known, as_of)
            if settled is None:
                continue
            status = "실제" if settled[1].startswith("통장") else "확정"
            entry.update({"amount": settled[0], "status": status, "source": settled[1]})
            if step < 0:
                entry["averaged"] = True
        else:
            amount = current_bill if step == 0 else next_bill
            entry.update({"amount": amount, "status": "예상", "source": "당월 제외 최근 12개월(최대) 결제분 평균"})
            if item is not None and step == 0:
                entry["usedSoFar"] = item.amount
                entry["usedAsOf"] = item.as_of.isoformat() if item.as_of else ""
                entry["usedSource"] = item.source
        out.append(entry)
    return out


def _vat_still_due(
    key: tuple[int, int],
    vat_by_month: dict[tuple[int, int], int],
    vat_paid: int,
    settled: set[tuple[int, int]],
) -> int:
    """Output VAT still to leave the bank in a filing month.

    A filing month listed as already paid is left out even when Jobis did not
    classify the withdrawal as 부가세납부.
    """
    if key in settled:
        return 0
    return max(0, vat_by_month.get(key, 0) - vat_paid)


def _vat_by_month(
    actuals: list[MonthActual],
    booked: list[PlannedSale],
    current: tuple[int, int],
    month_complete: bool,
) -> dict[tuple[int, int], int]:
    """Output VAT still to leave the bank, keyed by the filing month.

    Closed filing months stay on the Jobis balance, so they are omitted.
    A filing month that is still open is reduced later by VAT already paid.
    """
    due_amounts: dict[tuple[int, int], int] = {}

    def add(year: int, month: int, amount: int) -> None:
        if amount <= 0:
            return
        due = vat_due(year, month)
        if due < current or (due == current and month_complete):
            return
        due_amounts[due] = due_amounts.get(due, 0) + amount

    for row in actuals:
        add(row.year, row.month, sales_vat(row.sales))
    for plan in booked:
        add(plan.year, plan.month, plan.vat)
    return due_amounts


def _booked_plans(
    plans: list[PlannedSale],
    by_month: dict[tuple[int, int], MonthActual],
    as_of: date,
    month_complete: bool,
) -> list[PlannedSale]:
    kept: list[PlannedSale] = []
    for plan in plans:
        key = _key(plan.year, plan.month)
        actual = by_month.get(key)
        if actual and actual.sales >= int(plan.supply * 0.9):
            continue
        if key < _key(as_of.year, as_of.month):
            continue
        if key == _key(as_of.year, as_of.month) and month_complete:
            continue
        kept.append(plan)
    return kept


def _open_expenses(
    expenses: list[PlannedExpense],
    as_of: date,
    month_complete: bool,
) -> list[PlannedExpense]:
    """Keep expense plans whose cash has not already left in a closed month."""
    current = _key(as_of.year, as_of.month)
    kept: list[PlannedExpense] = []
    for expense in expenses:
        key = _key(expense.year, expense.month)
        if key < current or (key == current and month_complete):
            continue
        kept.append(expense)
    return kept


def _expense_amounts(expenses: list[PlannedExpense], key: tuple[int, int]) -> tuple[int, int]:
    supply = 0
    gross = 0
    for expense in expenses:
        if _key(expense.year, expense.month) != key:
            continue
        supply += expense.supply
        gross += expense.gross
    return supply, gross


def _plan_amounts(plans: list[PlannedSale], key: tuple[int, int], already_sales: int) -> tuple[int, int]:
    supply = 0
    gross = 0
    for plan in plans:
        if _key(plan.year, plan.month) != key:
            continue
        if already_sales >= int(plan.supply * 0.9):
            continue
        supply += plan.supply
        gross += plan.gross
    return supply, gross


def _won(amount: int) -> str:
    return f"{amount:,}"


def _bank_lines(
    bank_in: int,
    bank_out: int,
    card_paid: int,
    vat_paid: int,
    bank_out_lines: tuple[tuple[str, int], ...] = (),
    bank_in_lines: tuple[tuple[str, int], ...] = (),
) -> tuple[list[dict], list[dict]]:
    if bank_in_lines:
        income = _category_lines(bank_in_lines, bank_in, "통장 입금")
    else:
        income = [{"name": "통장 입금", "amount": bank_in, "note": "통장 입금"}] if bank_in else []
    if bank_out_lines:
        expense = _category_lines(bank_out_lines, bank_out, "통장 출금")
    else:
        paid_card = min(max(card_paid, 0), max(bank_out, 0))
        paid_vat = min(max(vat_paid, 0), max(bank_out - paid_card, 0))
        other = bank_out - paid_card - paid_vat
        expense = _category_lines(
            (
                ("신용/체크카드결제", paid_card),
                ("부가세납부", paid_vat),
                ("기타", other),
            ),
            bank_out,
            "통장 출금",
        )
    return income, expense


def _category_lines(lines: tuple[tuple[str, int], ...] | list, total: int, note: str) -> list[dict]:
    """Bank categories, largest first. A remainder keeps the detail equal to the month total."""
    ranked = sorted(((str(name), int(amount)) for name, amount in lines if int(amount) > 0), key=lambda item: (-item[1], item[0]))
    result = [{"name": name, "amount": amount, "note": note} for name, amount in ranked]
    used = sum(item["amount"] for item in result)
    if total > used:
        result.append({"name": "기타", "amount": total - used, "note": note})
    return result


def _sale_lines(plans: list[PlannedSale], key: tuple[int, int], already_sales: int = 0) -> list[dict]:
    lines = []
    for plan in plans:
        if _key(plan.year, plan.month) != key:
            continue
        if already_sales >= int(plan.supply * 0.9):
            continue
        lines.append(
            {
                "name": plan.note or "예정 매출",
                "amount": plan.gross,
                "note": f"{plan.day}일 · 공급가 {_won(plan.supply)}원 · 부가세 {_won(plan.vat)}원",
            }
        )
    return lines


def _expense_lines(expenses: list[PlannedExpense], key: tuple[int, int]) -> list[dict]:
    lines = []
    for expense in expenses:
        if _key(expense.year, expense.month) != key:
            continue
        lines.append(
            {
                "name": expense.note or "예정 지출",
                "amount": expense.gross,
                "note": f"{expense.day}일 · 공급가 {_won(expense.supply)}원 · 부가세 {_won(expense.vat)}원",
            }
        )
    return lines


def _actual_row(row: MonthActual) -> dict:
    income, expense = _bank_lines(
        row.bank_in,
        row.bank_out,
        row.card_paid,
        row.vat_paid,
        row.bank_out_lines,
        row.bank_in_lines,
    )
    return {
        "year": row.year,
        "month": row.month,
        "status": "실제",
        "sales": row.sales,
        "purchase": row.purchase,
        "card": row.card,
        "bankIn": row.bank_in,
        "bankOut": row.bank_out,
        "endCash": 0,
        "income": income,
        "expense": expense,
    }


def apply_actual_balances(rows: list[dict], balances: dict[tuple[int, int], int]) -> None:
    """Fill month-end cash for closed months from the Jobis balance series."""
    for row in rows:
        if row["status"] != "실제":
            continue
        key = (row["year"], row["month"])
        if key in balances:
            row["endCash"] = balances[key]


def _maturity_inflow(
    deposits: list[TimeDeposit], key: tuple[int, int], as_of: date
) -> tuple[int, list[dict]]:
    """Principal and after-tax interest returning to cash in this month, if maturity is still ahead of as_of."""
    total = 0
    lines: list[dict] = []
    for item in deposits:
        if (item.maturity.year, item.maturity.month) != key:
            continue
        if item.maturity <= as_of:
            continue
        total += item.principal + item.net_interest
        lines.append(
            {
                "name": item.note or "정기예금",
                "amount": item.principal,
                "note": f"{item.maturity.isoformat()} · 원금",
            }
        )
        if item.net_interest:
            lines.append(
                {
                    "name": "정기예금 이자(세후)",
                    "amount": item.net_interest,
                    "note": (
                        f"세전 {_won(item.gross_interest)}원 · "
                        f"제세 {_won(item.withholding)}원 (15.4%)"
                    ),
                }
            )
    return total, lines


def _depletion(rows: list[dict]) -> dict | None:
    for index, row in enumerate(rows):
        if row["endCash"] >= 0:
            continue
        opening = rows[index - 1]["endCash"] if index else 0
        length = calendar.monthrange(row["year"], row["month"])[1]
        outflow = row["bankOut"] or 1
        day = half_up(Decimal(opening) / Decimal(outflow) * Decimal(length))
        day = max(1, min(length, day))
        return {"year": row["year"], "month": row["month"], "day": day}
    return None
