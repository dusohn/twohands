import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from decimal import Decimal

from forecast import (
    CardCycle,
    MonthActual,
    PlannedExpense,
    PlannedSale,
    TimeDeposit,
    apply_actual_balances,
    billing_month,
    build_forecast,
    cycle_range,
    open_bill_month,
    time_deposit_interest,
    vat_due,
)


def month(
    year,
    month,
    sales=0,
    purchase=0,
    card=0,
    bank_in=0,
    bank_out=0,
    card_paid=0,
    vat_paid=0,
    bank_out_lines=(),
    card_bill_paid=0,
    hyundai_card_paid=0,
    nh_card_paid=0,
    hyundai_bill_paid=0,
    nh_bill_paid=0,
):
    return MonthActual(
        year,
        month,
        sales,
        purchase,
        card,
        bank_in,
        bank_out,
        card_paid,
        vat_paid,
        bank_out_lines,
        card_bill_paid=card_bill_paid,
        hyundai_card_paid=hyundai_card_paid,
        nh_card_paid=nh_card_paid,
        hyundai_bill_paid=hyundai_bill_paid,
        nh_bill_paid=nh_bill_paid,
    )


class ForecastTest(unittest.TestCase):
    def test_october_2026_ledger_uses_billing_cycles(self):
        actuals = [month(2026, m) for m in range(1, 7)]
        actuals += [
            month(2026, 7, purchase=414_600, bank_in=604_101, bank_out=179_780, card_paid=161_080),
            month(2026, 8, sales=42_000_000, card=7_191_225, bank_in=46_202_125, bank_out=5_628_584, card_paid=5_628_584),
            month(2026, 9, card=2_949_981, bank_in=35_948, bank_out=7_462_417, card_paid=7_456_887),
            month(2026, 10, card=1_627_595),
        ]
        balances = {
            (2026, 7): 424_321,
            (2026, 8): 40_997_862,
            (2026, 9): 33_571_393,
            (2026, 10): 33_571_393,
        }
        plans = [
            PlannedSale(2026, 11, 30, 56_000_000),
            PlannedSale(2027, 4, 30, 42_000_000),
        ]
        forecast = build_forecast(actuals, date(2026, 10, 12), 33_571_393, plans, first_card_cycle=(2026, 7))
        apply_actual_balances(forecast["rows"], balances)
        # Finished cycles are the card bills paid from the bank in Jul, Aug, Sep.
        # The Oct cycle (9/06~10/05) ended but has no statement, so it is skipped.
        self.assertEqual(forecast["baseExpense"], 4_415_517)
        self.assertEqual(forecast["currentMonthCard"], 4_415_517)
        by = {(row["year"], row["month"]): row for row in forecast["rows"]}
        self.assertEqual(by[(2026, 8)]["sales"], 42_000_000)
        self.assertEqual(by[(2026, 8)]["endCash"], 40_997_862)
        self.assertEqual(by[(2026, 8)]["card"], 5_628_584)
        self.assertEqual(by[(2026, 9)]["status"], "실제")
        self.assertEqual(by[(2026, 10)]["status"], "진행")
        self.assertEqual(by[(2026, 10)]["card"], 4_415_517)
        self.assertEqual(by[(2026, 10)]["bankOut"], 4_415_517 + 4_200_000)
        self.assertEqual(by[(2026, 10)]["endCash"], 24_955_876)
        self.assertEqual(by[(2026, 11)]["status"], "예정")
        self.assertEqual(by[(2026, 11)]["bankIn"], 61_600_000)
        self.assertEqual(by[(2026, 11)]["bankOut"], 4_415_517)
        self.assertEqual(by[(2026, 11)]["endCash"], 82_140_359)
        self.assertEqual(by[(2027, 1)]["bankOut"], 4_415_517 + 5_600_000)
        self.assertEqual(by[(2027, 4)]["bankIn"], 46_200_000)
        self.assertEqual(by[(2027, 7)]["bankOut"], 4_415_517 + 4_200_000)
        self.assertEqual(forecast["depletion"], {"year": 2029, "month": 2, "day": 24})
        cycles = {item["billMonth"]: item for item in forecast["cardCycles"]}
        self.assertEqual(cycles["2026-09"]["from"], "2026-08-06")
        self.assertEqual(cycles["2026-09"]["to"], "2026-09-05")
        self.assertEqual(cycles["2026-09"]["status"], "실제")
        self.assertEqual(cycles["2026-10"]["status"], "예상")

    def test_bill_is_usage_from_the_sixth_of_last_month_to_the_fifth(self):
        self.assertEqual(billing_month(date(2026, 11, 5)), (2026, 11))
        self.assertEqual(billing_month(date(2026, 11, 6)), (2026, 12))
        self.assertEqual(billing_month(date(2026, 11, 7)), (2026, 12))
        self.assertEqual(billing_month(date(2026, 12, 31)), (2027, 1))
        self.assertEqual(cycle_range(2026, 12), (date(2026, 11, 6), date(2026, 12, 5)))
        self.assertEqual(cycle_range(2027, 1), (date(2026, 12, 6), date(2027, 1, 5)))
        # On the 6th the cycle ending on the 5th is finished and the next one opens.
        self.assertEqual(open_bill_month(date(2026, 12, 5)), (2026, 12))
        self.assertEqual(open_bill_month(date(2026, 12, 6)), (2027, 1))

    def test_december_bill_is_the_actual_november_7_to_december_5_usage(self):
        actuals = [
            month(2026, 8, card=7_191_225, bank_out=5_628_584, card_paid=5_628_584),
            month(2026, 9, card=2_949_981, bank_out=7_456_887, card_paid=7_456_887),
            month(2026, 10, card=3_050_668, bank_out=3_088_141, card_paid=3_088_141),
            month(2026, 11, card=7_992_038, bank_out=9_392_293, card_paid=9_392_293),
            month(2026, 12),
        ]
        so_far = CardCycle(2026, 12, 1_457_638, date(2026, 11, 24), False, "현대카드 매출내역")
        forecast = build_forecast(actuals, date(2026, 12, 1), 29_206_082, [], card_cycles=[so_far])
        # Later months: average of every bill before December (Aug–Nov, fewer than 12).
        self.assertEqual(forecast["baseExpense"], 6_391_476)
        # December itself is the usage actually recorded, not max(average, usage).
        self.assertEqual(forecast["currentMonthCard"], 1_457_638)
        self.assertEqual(forecast["nextMonthCard"], 6_391_476)
        by = {(row["year"], row["month"]): row for row in forecast["rows"]}
        self.assertNotEqual(by[(2026, 12)]["card"], 7_992_038)
        self.assertEqual(by[(2026, 12)]["bankOut"], 1_457_638)
        self.assertEqual(by[(2026, 12)]["expense"][0]["note"], "11/06~12/05 사용분 · 실제 사용액")
        self.assertEqual(by[(2027, 1)]["bankOut"], 6_391_476)
        self.assertEqual(by[(2026, 11)]["card"], 9_392_293)
        cycles = {item["billMonth"]: item for item in forecast["cardCycles"]}
        self.assertEqual(cycles["2026-12"]["usedSoFar"], 1_457_638)
        self.assertEqual(cycles["2026-12"]["status"], "실제(진행)")
        self.assertEqual(cycles["2027-01"]["status"], "예상")
        self.assertEqual(cycles["2026-11"]["amount"], 9_392_293)

        # Usage above the average is the bill too.
        big = CardCycle(2026, 12, 8_000_000, date(2026, 12, 3), False, "자비스")
        heavy = build_forecast(actuals, date(2026, 12, 3), 29_206_082, [], card_cycles=[big])
        self.assertEqual(heavy["currentMonthCard"], 8_000_000)

        # From the 6th the December cycle is finished; a complete statement is used as is.
        done = CardCycle(2026, 12, 2_100_000, date(2026, 12, 6), True, "현대카드 청구서")
        closed = build_forecast(actuals, date(2026, 12, 10), 29_206_082, [], card_cycles=[done])
        self.assertEqual(closed["currentMonthCard"], 2_100_000)
        december = next(row for row in closed["rows"] if (row["year"], row["month"]) == (2026, 12))
        self.assertEqual(december["bankOut"], 2_100_000)
        # The current month stays out of the average (Aug–Nov).
        self.assertEqual(closed["baseExpense"], 6_391_476)

        # After the 25th the bill paid from the bank is the bill; nothing more is added.
        paid = [*actuals[:-1], month(2026, 12, bank_out=2_000_000, card_paid=2_000_000, card_bill_paid=2_000_000)]
        after = build_forecast(paid, date(2026, 12, 26), 27_206_082, [])
        december = next(row for row in after["rows"] if (row["year"], row["month"]) == (2026, 12))
        self.assertEqual(after["currentMonthCard"], 2_000_000)
        self.assertEqual(december["bankOut"], 2_000_000)
        self.assertEqual(december["endCash"], 27_206_082)

    def test_later_months_average_up_to_twelve_bills_from_the_first_full_cycle(self):
        actuals = [month(2026, 7, card_paid=161_080)]
        actuals += [month(2026, 8, card_paid=5_628_584), month(2026, 9, card_paid=7_456_887)]
        actuals += [month(2026, 10, card_paid=3_088_141), month(2026, 11, card_paid=9_392_293), month(2026, 12)]
        forecast = build_forecast(actuals, date(2026, 12, 1), 29_206_082, [], first_card_cycle=(2026, 8))
        # July is a partial start-up cycle and is left out: Aug, Sep, Oct, Nov.
        self.assertEqual(forecast["baseExpense"], 6_391_476)
        averaged = [item["billMonth"] for item in forecast["cardCycles"] if item.get("averaged")]
        self.assertEqual(averaged, ["2026-08", "2026-09", "2026-10", "2026-11"])
        with_july = build_forecast(actuals, date(2026, 12, 1), 29_206_082, [], first_card_cycle=(2026, 7))
        self.assertEqual(with_july["baseExpense"], 5_145_397)

        # With more than twelve bills only the last twelve count.
        many = []
        for index in range(15):
            year, mon = divmod(index + 7, 12)
            many.append(month(2026 + year, mon + 1, card_paid=1_000_000 if index < 3 else 2_000_000))
        year, mon = divmod(15 + 7, 12)
        many.append(month(2026 + year, mon + 1))
        capped = build_forecast(many, date(2026 + year, mon + 1, 1), 10_000_000, [], first_card_cycle=(2026, 8))
        self.assertEqual(capped["baseExpense"], 2_000_000)
        self.assertEqual(len([item for item in capped["cardCycles"] if item.get("averaged")]), 12)

    def test_a_prepayment_before_the_25th_is_not_the_whole_bill(self):
        actuals = [
            month(2026, 8, card_paid=5_628_584),
            month(2026, 9, card_paid=7_456_887),
            month(2026, 10, card_paid=3_088_141),
            month(2026, 11, bank_out=450_600, card_paid=450_600),
        ]
        forecast = build_forecast(actuals, date(2026, 11, 25), 88_114_537, [])
        self.assertEqual(forecast["baseExpense"], 5_391_204)
        self.assertEqual(forecast["currentMonthCard"], 5_391_204)
        november = next(row for row in forecast["rows"] if (row["year"], row["month"]) == (2026, 11))
        self.assertEqual(november["bankOut"], 5_391_204)
        self.assertEqual(november["endCash"], 88_114_537 - (5_391_204 - 450_600))

    def test_forecast_card_uses_the_average_of_the_last_three_billing_cycles(self):
        actuals = [
            month(2026, 7, card=1_000_000),
            month(2026, 8, card=7_191_225, card_paid=1_000_000),
            month(2026, 9, card=2_949_981, card_paid=7_191_225),
            month(2026, 10, card=3_050_668, card_paid=2_949_981),
            month(2026, 11, card=6_323_300),
        ]
        # As of 11/02 the November cycle (10/06~11/05) is still open.
        forecast = build_forecast(actuals, date(2026, 11, 2), 26_965_137, [])
        self.assertEqual(forecast["baseExpense"], 3_713_735)
        self.assertEqual(forecast["currentMonthCard"], 3_713_735)
        by = {(row["year"], row["month"]): row for row in forecast["rows"]}
        self.assertEqual(by[(2026, 11)]["bankOut"], 3_713_735)
        self.assertEqual(by[(2026, 12)]["bankOut"], 3_713_735)

        used = CardCycle(2026, 11, 6_323_300, date(2026, 11, 2))
        above = build_forecast(actuals, date(2026, 11, 2), 26_965_137, [], card_cycles=[used])
        self.assertEqual(above["currentMonthCard"], 6_323_300)
        november = next(row for row in above["rows"] if (row["year"], row["month"]) == (2026, 11))
        self.assertEqual(november["bankOut"], 6_323_300)
        december = next(row for row in above["rows"] if (row["year"], row["month"]) == (2026, 12))
        self.assertEqual(december["bankOut"], 3_713_735)

        below = build_forecast(
            actuals, date(2026, 11, 2), 26_965_137, [], card_cycles=[CardCycle(2026, 11, 100_000)]
        )
        # Recorded usage is the bill even below the average.
        self.assertEqual(below["currentMonthCard"], 100_000)
        self.assertEqual(below["nextMonthCard"], 3_713_735)

    def test_booked_sale_is_not_added_twice(self):
        actuals = [month(2026, 11, sales=56_000_000, card=3_000_000, bank_in=61_600_000)]
        forecast = build_forecast(
            actuals,
            date(2026, 11, 30),
            80_000_000,
            [PlannedSale(2026, 11, 30, 56_000_000)],
        )
        november = forecast["rows"][0]
        self.assertEqual(november["status"], "실제")
        self.assertEqual(november["sales"], 56_000_000)
        self.assertEqual(november["endCash"], 80_000_000)
        self.assertEqual(sum(1 for row in forecast["rows"] if (row["year"], row["month"]) == (2026, 11)), 1)

    def test_closed_october_keeps_the_bank_balance(self):
        actuals = [
            month(2026, 9, card=2_949_981, card_paid=2_949_981),
            month(
                2026,
                10,
                card=2_690_268,
                bank_in=29_135,
                bank_out=6_635_391,
                card_paid=3_088_141,
                vat_paid=3_542_780,
                card_bill_paid=3_088_141,
            ),
        ]
        forecast = build_forecast(
            actuals,
            date(2026, 10, 31),
            26_965_137,
            [PlannedSale(2026, 11, 30, 56_000_000, "부가세 별도, 월말 입금")],
            expenses=[PlannedExpense(2026, 11, 30, 4_500_000, "침대구입")],
        )
        octobers = [row for row in forecast["rows"] if (row["year"], row["month"]) == (2026, 10)]
        self.assertEqual(len(octobers), 1)
        self.assertEqual(octobers[0]["status"], "실제")
        self.assertEqual(octobers[0]["bankOut"], 6_635_391)
        self.assertEqual(octobers[0]["endCash"], 26_965_137)
        self.assertEqual(
            octobers[0]["expense"],
            [
                {"name": "부가세납부", "amount": 3_542_780, "note": "통장 출금"},
                {"name": "신용/체크카드결제", "amount": 3_088_141, "note": "통장 출금"},
                {"name": "기타", "amount": 4_470, "note": "통장 출금"},
            ],
        )
        self.assertTrue(all("예상" not in line["note"] for line in octobers[0]["expense"]))
        categorized = build_forecast(
            [
                month(
                    2026,
                    10,
                    bank_out=6_635_391,
                    bank_out_lines=(("부가세납부", 3_542_780), ("신용/체크카드결제", 3_088_141), ("수수료", 4_470)),
                )
            ],
            date(2026, 10, 31),
            26_965_137,
            [],
            expenses=[PlannedExpense(2026, 10, 30, 4_500_000, "침대구입")],
        )
        closed = categorized["rows"][0]
        self.assertEqual(
            [line["name"] for line in closed["expense"]],
            ["부가세납부", "신용/체크카드결제", "수수료"],
        )
        self.assertEqual(closed["bankOut"], 6_635_391)
        november = next(row for row in forecast["rows"] if row["month"] == 11)
        # As of 10/31 the November bill is the average of the bills before October (only Sep is known).
        self.assertEqual(november["bankOut"], 2_949_981 + 4_950_000)
        self.assertEqual(november["endCash"], 26_965_137 - november["bankOut"] + 61_600_000)

    def test_output_vat_is_paid_in_january_april_july_october(self):
        self.assertEqual(vat_due(2026, 2), (2026, 4))
        self.assertEqual(vat_due(2026, 5), (2026, 7))
        self.assertEqual(vat_due(2026, 8), (2026, 10))
        self.assertEqual(vat_due(2026, 11), (2027, 1))
        actuals = [
            month(2026, 2, sales=10_000_000),
            month(2026, 3),
        ]
        forecast = build_forecast(
            actuals,
            date(2026, 3, 15),
            20_000_000,
            [PlannedSale(2026, 3, 31, 5_000_000)],
        )
        by = {(row["year"], row["month"]): row for row in forecast["rows"]}
        self.assertEqual(by[(2026, 3)]["bankOut"], 0)
        self.assertEqual(by[(2026, 4)]["bankOut"], 1_500_000)
        self.assertEqual(by[(2026, 7)]["bankOut"], 0)

    def test_settled_july_to_september_vat_leaves_october_and_keeps_later_vat(self):
        actuals = [
            month(2026, 8, sales=42_000_000),
            month(2026, 9, card=2_949_981, card_paid=2_949_981),
            month(2026, 10, card=2_563_958, bank_out=3_542_780),
        ]
        forecast = build_forecast(
            actuals,
            date(2026, 10, 25),
            30_028_613,
            [PlannedSale(2026, 11, 30, 56_000_000)],
            expenses=[PlannedExpense(2026, 10, 30, 4_500_000, "침대구입")],
            settled_vat=[(2026, 10)],
        )
        by = {(row["year"], row["month"]): row for row in forecast["rows"]}
        self.assertEqual(by[(2026, 10)]["bankOut"], 11_442_761)
        self.assertEqual(by[(2026, 10)]["endCash"], 22_128_632)
        self.assertEqual(by[(2027, 1)]["bankOut"], 5_600_000 + 2_949_981)

    def test_month_lines_match_cash_and_name_october_vat(self):
        actuals = [
            month(2026, 8, sales=42_000_000, bank_in=46_202_125, bank_out=5_628_584, card_paid=5_628_584),
            month(2026, 9, card=2_949_981, bank_in=35_948, bank_out=7_462_417, card_paid=7_456_887),
            month(2026, 10, card=2_563_958, bank_out=3_542_780, vat_paid=3_542_780),
        ]
        forecast = build_forecast(
            actuals,
            date(2026, 10, 25),
            30_028_613,
            [PlannedSale(2026, 11, 30, 56_000_000, "부가세 별도, 월말 입금")],
            expenses=[
                PlannedExpense(2026, 10, 30, 4_500_000, "침대구입"),
                PlannedExpense(2026, 12, 25, 1_800_000, "현탁 핸드폰"),
            ],
            settled_vat=[(2026, 10)],
        )
        by = {(row["year"], row["month"]): row for row in forecast["rows"]}
        for row in forecast["rows"]:
            self.assertEqual(sum(line["amount"] for line in row["income"]), row["bankIn"])
            self.assertEqual(sum(line["amount"] for line in row["expense"]), row["bankOut"])
        self.assertEqual(
            by[(2026, 9)]["expense"],
            [
                {"name": "신용/체크카드결제", "amount": 7_456_887, "note": "통장 출금"},
                {"name": "기타", "amount": 5_530, "note": "통장 출금"},
            ],
        )
        self.assertEqual(
            by[(2026, 10)]["expense"],
            [
                {"name": "부가세납부", "amount": 3_542_780, "note": "통장 출금"},
                {"name": "카드 대금", "amount": 6_542_736, "note": "9/06~10/05 사용분 · 예상"},
                {"name": "침대구입", "amount": 4_950_000, "note": "30일 · 공급가 4,500,000원 · 부가세 450,000원"},
            ],
        )
        self.assertEqual(
            by[(2026, 11)]["income"],
            [
                {
                    "name": "부가세 별도, 월말 입금",
                    "amount": 61_600_000,
                    "note": "30일 · 공급가 56,000,000원 · 부가세 5,600,000원",
                }
            ],
        )
        self.assertEqual(
            by[(2026, 11)]["expense"], [{"name": "카드 대금", "amount": 6_542_736, "note": "10/06~11/05 사용분 · 예상"}]
        )
        self.assertEqual(
            by[(2026, 12)]["expense"][1],
            {"name": "현탁 핸드폰", "amount": 1_980_000, "note": "25일 · 공급가 1,800,000원 · 부가세 180,000원"},
        )

    def test_vat_already_paid_this_month_is_not_charged_again(self):
        actuals = [
            month(2026, 8, sales=42_000_000),
            month(2026, 9),
            month(2026, 10, bank_out=1_000_000, vat_paid=1_000_000),
        ]
        forecast = build_forecast(actuals, date(2026, 10, 12), 10_000_000, [])
        october = next(row for row in forecast["rows"] if row["month"] == 10)
        self.assertEqual(october["bankOut"], 4_200_000)
        self.assertEqual(october["endCash"], 6_800_000)

    def test_planned_expense_is_paid_with_vat_and_does_not_reduce_output_vat(self):
        forecast = build_forecast(
            [month(2026, 10)],
            date(2026, 10, 12),
            10_000_000,
            [PlannedSale(2026, 11, 30, 1_000_000)],
            expenses=[
                PlannedExpense(2026, 9, 30, 5_000_000),
                PlannedExpense(2026, 10, 20, 2_000_000),
                PlannedExpense(2026, 12, 15, 1_000_000, "외주"),
            ],
        )
        by = {(row["year"], row["month"]): row for row in forecast["rows"]}
        self.assertEqual(by[(2026, 10)]["status"], "예정")
        self.assertEqual(by[(2026, 10)]["purchase"], 2_000_000)
        self.assertEqual(by[(2026, 10)]["bankOut"], 2_200_000)
        self.assertEqual(by[(2026, 10)]["endCash"], 7_800_000)
        self.assertEqual(by[(2026, 11)]["bankIn"], 1_100_000)
        self.assertEqual(by[(2026, 12)]["status"], "예정")
        self.assertEqual(by[(2026, 12)]["purchase"], 1_000_000)
        self.assertEqual(by[(2026, 12)]["bankOut"], 1_100_000)
        self.assertEqual(by[(2026, 12)]["endCash"], 7_800_000)
        self.assertEqual(by[(2027, 1)]["bankOut"], 100_000)


    def test_time_deposit_principal_returns_in_the_maturity_month(self):
        actuals = [
            month(2026, 10, card=3_000_000, card_paid=3_000_000),
            month(2026, 11, card=3_000_000, bank_out=200_000, card_paid=200_000, card_bill_paid=200_000),
        ]
        forecast = build_forecast(
            actuals,
            date(2026, 11, 26),
            29_000_000,
            [],
            time_deposits=[
                TimeDeposit(50_000_000, date(2026, 11, 26), date(2027, 11, 25), "정기예금"),
            ],
        )
        # The October bill is the only month before November with a known bill.
        self.assertEqual(forecast["baseExpense"], 3_000_000)
        november = next(row for row in forecast["rows"] if row["year"] == 2026 and row["month"] == 11)
        self.assertNotIn(50_000_000, [line["amount"] for line in november["expense"]])
        matured = next(row for row in forecast["rows"] if row["year"] == 2027 and row["month"] == 11)
        self.assertEqual(matured["bankIn"], 50_000_000)
        self.assertEqual(matured["income"][0]["amount"], 50_000_000)
        october = next(row for row in forecast["rows"] if row["year"] == 2027 and row["month"] == 10)
        self.assertEqual(matured["endCash"], october["endCash"] - matured["bankOut"] + 50_000_000)

    def test_time_deposit_interest_uses_one_year_simple_rate_and_15_4_percent_tax(self):
        self.assertEqual(time_deposit_interest(50_000_000, Decimal("3.63")), (1_815_000, 279_510, 1_535_490))
        actuals = [
            month(2026, 10, card=3_000_000, card_paid=3_000_000),
            month(2026, 11, card=3_000_000, bank_out=200_000, card_paid=200_000, card_bill_paid=200_000),
        ]
        gross, tax, net = time_deposit_interest(50_000_000, Decimal("3.63"))
        forecast = build_forecast(
            actuals,
            date(2026, 11, 26),
            29_000_000,
            [],
            time_deposits=[
                TimeDeposit(
                    50_000_000,
                    date(2026, 11, 26),
                    date(2027, 11, 25),
                    "정기예금",
                    Decimal("3.63"),
                    gross,
                    tax,
                    net,
                ),
            ],
        )
        matured = next(row for row in forecast["rows"] if row["year"] == 2027 and row["month"] == 11)
        self.assertEqual(matured["bankIn"], 51_535_490)
        self.assertEqual(matured["income"][0]["name"], "정기예금")
        self.assertEqual(matured["income"][0]["amount"], 50_000_000)
        self.assertEqual(matured["income"][1]["name"], "정기예금 이자(세후)")
        self.assertEqual(matured["income"][1]["amount"], 1_535_490)
        self.assertIn("1,815,000", matured["income"][1]["note"])
        self.assertIn("279,510", matured["income"][1]["note"])
        october = next(row for row in forecast["rows"] if row["year"] == 2027 and row["month"] == 10)
        self.assertEqual(matured["endCash"], october["endCash"] - matured["bankOut"] + 51_535_490)

    def test_nh_cycle_is_the_third_through_the_second(self):
        self.assertEqual(cycle_range(2026, 12, "nh"), (date(2026, 11, 3), date(2026, 12, 2)))
        self.assertEqual(cycle_range(2026, 12), (date(2026, 11, 6), date(2026, 12, 5)))

    def test_one_nh_statement_is_the_future_estimate_and_installments_stay_on_their_month(self):
        actuals = [month(2026, 11), month(2026, 12)]
        forecast = build_forecast(
            actuals,
            date(2026, 12, 7),
            10_000_000,
            [],
            card_cycles=[
                CardCycle(
                    2026, 12, 2_356_726, as_of=date(2026, 12, 2), complete=True,
                    source="농협카드 이용대금명세서", issuer="nh", pay_day=28,
                ),
                CardCycle(
                    2027, 1, 100_000, complete=False,
                    source="농협카드 이용대금명세서 · 할부 잔여 (가게)", issuer="nh", pay_day=28,
                ),
            ],
        )
        self.assertEqual(forecast["hyundaiCard"], 0)
        self.assertEqual(forecast["nhCard"], 2_356_726)
        self.assertEqual(forecast["currentMonthCard"], 2_356_726)
        self.assertEqual(forecast["nhBase"], 2_356_726)
        self.assertEqual(forecast["nextMonthCard"], 2_356_726)
        december = next(row for row in forecast["rows"] if row["year"] == 2026 and row["month"] == 12)
        self.assertEqual(
            next(line for line in december["expense"] if line["name"] == "농협 카드대금")["amount"],
            2_356_726,
        )
        january = next(row for row in forecast["rows"] if row["year"] == 2027 and row["month"] == 1)
        self.assertEqual(
            next(line for line in january["expense"] if line["name"] == "농협 카드대금")["amount"],
            2_456_726,
        )
        self.assertEqual(january["card"], 2_456_726)

    def test_hyundai_payment_on_the_25th_does_not_drop_the_unpaid_nh_bill(self):
        actuals = [
            month(2026, 11, card=5_000_000, card_paid=5_000_000, card_bill_paid=5_000_000),
            month(
                2026, 12,
                bank_out=2_465_928,
                card_paid=2_465_928,
                card_bill_paid=2_465_928,
                hyundai_card_paid=2_465_928,
                hyundai_bill_paid=2_465_928,
            ),
        ]
        forecast = build_forecast(
            actuals,
            date(2026, 12, 26),
            20_000_000,
            [],
            card_cycles=[
                CardCycle(
                    2026, 12, 2_465_928, as_of=date(2026, 12, 5), complete=True,
                    source="현대카드 매출내역", issuer="hyundai",
                ),
                CardCycle(
                    2026, 12, 2_356_726, as_of=date(2026, 12, 2), complete=True,
                    source="농협카드 이용대금명세서", issuer="nh", pay_day=28,
                ),
            ],
        )
        self.assertEqual(forecast["currentMonthCard"], 2_465_928 + 2_356_726)
        december = next(row for row in forecast["rows"] if row["year"] == 2026 and row["month"] == 12)
        names = [line["name"] for line in december["expense"]]
        self.assertIn("농협 카드대금", names)
        self.assertNotIn("현대 카드대금", names)
        self.assertNotIn("카드 대금", names)
        self.assertEqual(
            next(line for line in december["expense"] if line["name"] == "농협 카드대금")["amount"],
            2_356_726,
        )

    def test_nh_one_off_transactions_are_left_out_of_later_month_estimates(self):
        actuals = [month(2026, 11), month(2026, 12)]
        forecast = build_forecast(
            actuals,
            date(2026, 12, 7),
            10_000_000,
            [],
            card_cycles=[
                CardCycle(
                    2026, 12, 2_356_726, as_of=date(2026, 12, 2), complete=True,
                    source="농협카드 이용대금명세서", issuer="nh", pay_day=28,
                    recurring=353_900,
                ),
            ],
        )
        self.assertEqual(forecast["nhCard"], 2_356_726)
        self.assertEqual(forecast["currentMonthCard"], 2_356_726)
        self.assertEqual(forecast["nhBase"], 353_900)
        self.assertEqual(forecast["nextMonthCard"], 353_900)
        december = next(row for row in forecast["rows"] if row["year"] == 2026 and row["month"] == 12)
        self.assertEqual(
            next(line for line in december["expense"] if line["name"] == "농협 카드대금")["amount"],
            2_356_726,
        )
        january = next(row for row in forecast["rows"] if row["year"] == 2027 and row["month"] == 1)
        self.assertEqual(
            next(line for line in january["expense"] if line["name"] == "농협 카드대금")["amount"],
            353_900,
        )

    def test_bank_only_nh_payment_is_not_the_future_estimate(self):
        actuals = [
            month(2026, 11, card_paid=22_000, card_bill_paid=22_000, nh_card_paid=22_000, nh_bill_paid=22_000),
            month(2026, 12),
        ]
        forecast = build_forecast(
            actuals,
            date(2026, 12, 7),
            10_000_000,
            [],
            card_cycles=[
                CardCycle(
                    2026, 12, 2_356_726, as_of=date(2026, 12, 2), complete=True,
                    source="농협카드 이용대금명세서", issuer="nh", pay_day=28,
                ),
            ],
        )
        self.assertEqual(forecast["nhBase"], 2_356_726)
        self.assertNotEqual(forecast["nhBase"], 1_189_363)

if __name__ == "__main__":
    unittest.main()
