import json
import re
import os
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from jobis_client import JobisClient
from refresh_jobis import (
    assemble_cashflow,
    fetch_jobis_cards,
    forecast_document,
    load_bank_nh,
    parse_bank_nh,
)

ROOT = Path(__file__).resolve().parents[1]


def _plans():
    """Plans as saved on 2026-11-29, fixed so the tests do not follow later edits."""
    return {
        "sales": [
            {"date": "2026-11-30", "supply": 56_000_000, "note": "AX 중도금"},
            {"date": "2027-01-31", "supply": 27_000_000, "note": "NRV"},
            {"date": "2027-04-30", "supply": 42_000_000, "note": "AX 잔금"},
            {"date": "2027-10-31", "supply": 50_000_000, "note": "MES"},
        ],
        "expenses": [
            {"date": "2026-11-30", "supply": 4_500_000, "note": "침대구입"},
            {"date": "2026-12-25", "supply": 1_800_000, "note": "현탁 핸드폰"},
        ],
    }


def _month(year, month, **kwargs):
    row = {
        "year": year,
        "month": month,
        "sales": 0,
        "purchase": 0,
        "card": 0,
        "bankIn": 0,
        "bankOut": 0,
        "cardPaid": 0,
        "vatPaid": 0,
        "bankInLines": [],
        "bankOutLines": [],
        "endCash": 0,
    }
    row.update(kwargs)
    return row


def _previous():
    """Published shape on 2026-11-24, trimmed to the months the forecast reads."""
    return {
        "company": "주식회사 투핸즈",
        "source": "농협 통장 · 현대카드",
        "asOf": "2026-11-24",
        "currency": "KRW",
        "cashNow": 26_965_137,
        "actuals": [
            _month(2026, 8, card=7_191_225, bankIn=46_202_125, bankOut=5_628_584, cardPaid=5_628_584),
            _month(2026, 9, card=2_949_981, bankIn=35_948, bankOut=7_462_417, cardPaid=7_456_887),
            _month(
                2026,
                10,
                card=3_050_668,
                bankIn=29_135,
                bankOut=6_635_391,
                cardPaid=3_088_141,
                vatPaid=3_542_780,
                bankOutLines=[{"name": "부가세납부", "amount": 3_542_780}],
            ),
            _month(2026, 11, sales=56_000_000, card=7_992_038),
        ],
        "balances": {"2026-10": 26_965_137, "2026-11": 26_965_137},
        "cardMixMonth": "2026-11",
        "cardMix": [{"name": "항공사", "amount": 6_291_600}, {"name": "나머지", "amount": 1_700_438}],
        "cardMixSource": "현대카드 매출내역",
        "cardMixNote": "11월 25일 결제 예정 6,534,400원",
    }


def _today_bank():
    return {
        "account": "****6481",
        "queriedAt": "2026-11-25T13:43:24+09:00",
        "balance": 88_114_537,
        "available": 88_114_537,
        "transactions": [
            {
                "datetime": "2026-11-18T20:03:16+09:00",
                "deposit": 61_600_000,
                "withdrawal": 0,
                "balanceAfter": 88_114_537,
                "description": "E-하나은행",
                "memo": "(주)더린킨",
            },
            {
                "datetime": "2026-11-17T08:42:30+09:00",
                "deposit": 0,
                "withdrawal": 450_600,
                "balanceAfter": 26_514_537,
                "description": "실시간이체",
                "memo": "현대카드",
            },
        ],
    }


class BankFileTest(unittest.TestCase):
    def test_committed_file_is_a_masked_quick_lookup(self):
        bank = load_bank_nh()
        self.assertEqual(bank["account"], "****6481")
        self.assertEqual(bank["balance"], bank["available"])
        self.assertGreater(bank["balance"], 0)
        self.assertIsInstance(bank["transactions"], list)
        raw = (ROOT / "data" / "bank_nh.json").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"\d{10,}", raw))

    def test_full_account_number_is_rejected_without_echoing_it(self):
        full = "3010987654321"
        with self.assertRaises(ValueError) as caught:
            parse_bank_nh({**_today_bank(), "account": full})
        self.assertNotIn(full, str(caught.exception))

    def test_timestamp_without_a_zone_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_bank_nh({**_today_bank(), "queriedAt": "2026-11-25T13:43:24"})

    def test_exact_duplicate_transactions_count_once(self):
        payload = _today_bank()
        payload["transactions"] = payload["transactions"] + [dict(payload["transactions"][0])]
        bank = parse_bank_nh(payload)
        self.assertEqual(len(bank["transactions"]), 2)


class RefreshTest(unittest.TestCase):
    def test_jobis_outage_keeps_cards_and_uses_the_nh_balance(self):
        previous = _previous()
        updated = assemble_cashflow(previous, _today_bank(), None, _plans(), nh_tx_docs=[])
        self.assertEqual(updated["cashNow"], 88_114_537)
        self.assertEqual(updated["asOf"], "2026-11-25")
        self.assertEqual(updated["source"], "농협 통장 · 현대카드")
        self.assertTrue(updated["cardFallback"])
        self.assertEqual(updated["cardAsOf"], "2026-11-24")
        # The November bill (10/06~11/05) is not paid yet on the 25th morning:
        # the average of the Aug, Sep, Oct bills paid from the bank.
        self.assertEqual(updated["currentMonthCard"], 5_391_204)
        self.assertEqual(updated["baseExpense"], 5_391_204)
        november_lines = [item for item in updated["cardMixLines"] if item["date"].startswith("2026-11")]
        self.assertEqual(updated["cardMixMonth"], "2026-11")
        self.assertEqual(sum(item["amount"] for item in updated["cardMix"]), sum(item["amount"] for item in november_lines))
        # 11월 매출 8,263,068원에서 11월 29일 이니시스 취소 34,047원을 뺍니다.
        self.assertEqual(sum(item["amount"] for item in updated["cardMix"]), 8_229_021)
        self.assertTrue(november_lines)
        self.assertNotIn("5810", json.dumps(updated["cardMixLines"], ensure_ascii=False))
        self.assertNotIn("자비스 숫자로", " ".join(updated["assumptions"]))
        self.assertIn(updated["depletion"]["year"], (2029,))

        november = next(row for row in updated["actuals"] if row["month"] == 11)
        self.assertEqual(november["bankIn"], 61_600_000)
        self.assertEqual(november["bankOut"], 450_600)
        self.assertEqual(november["cardPaid"], 450_600)
        self.assertEqual(november["sales"], 56_000_000)
        self.assertEqual(november["card"], 7_992_038)
        self.assertEqual(november["bankInLines"], [{"name": "(주)더린킨", "amount": 61_600_000}])
        self.assertEqual(november["bankOutLines"], [{"name": "현대카드", "amount": 450_600}])

        october = next(row for row in updated["actuals"] if row["month"] == 10)
        self.assertEqual(october["bankOut"], 6_635_391)
        self.assertEqual(october["vatPaid"], 3_542_780)
        self.assertEqual(october["bankOutLines"][0]["name"], "부가세납부")

        forecast = next(row for row in updated["rows"] if row["year"] == 2026 and row["month"] == 11)
        self.assertEqual(forecast["bankIn"], 61_600_000)
        self.assertEqual(forecast["bankOut"], 450_600 + (5_391_204 - 450_600) + 4_950_000)
        self.assertEqual(forecast["endCash"], 78_223_933)
        self.assertEqual([line["name"] for line in forecast["income"]], ["(주)더린킨"])
        self.assertNotIn("AX 중도금", [line["name"] for line in forecast["income"]])
        paid = next(line for line in forecast["expense"] if line["amount"] == 450_600)
        self.assertEqual(paid["name"], "현대카드")

        december = next(row for row in updated["rows"] if row["year"] == 2026 and row["month"] == 12)
        # December bill = 11/06~12/05 usage: max(average, 1,457,638 so far).
        self.assertEqual(december["bankOut"], 5_391_204 + 1_980_000)
        self.assertEqual(december["expense"][0]["note"], "11/06~12/05 사용분 · 예상")
        self.assertEqual(previous["cashNow"], 26_965_137)
        self.assertEqual(previous["actuals"][-1]["bankIn"], 0)

    def test_newer_jobis_cards_do_not_replace_the_bank(self):
        cards = {
            "asOf": "2026-11-25",
            "cards": {(2026, 11): 8_100_000, (2026, 10): 3_050_668, (2026, 9): 2_949_981, (2026, 8): 7_191_225},
            "cardMix": [{"name": "항공", "amount": 8_100_000}],
            "cardMixMonth": "2026-10",
        }
        updated = assemble_cashflow(_previous(), _today_bank(), cards, _plans(), nh_tx_docs=[])
        self.assertEqual(updated["cashNow"], 88_114_537)
        self.assertFalse(updated["cardFallback"])
        self.assertEqual(updated["source"], "농협 통장 · 자비스 카드")
        self.assertEqual(updated["cardAsOf"], "2026-11-25")
        self.assertEqual(updated["cardMixSource"], "현대카드 사용내역")
        self.assertTrue(updated["cardMixLines"])
        november = next(row for row in updated["actuals"] if row["month"] == 11)
        self.assertEqual(november["card"], 8_100_000)
        self.assertEqual(november["bankIn"], 61_600_000)
        self.assertEqual(november["bankOut"], 450_600)
        forecast = next(row for row in updated["rows"] if row["month"] == 11 and row["year"] == 2026)
        self.assertEqual(forecast["bankIn"], 61_600_000)

    def test_older_jobis_snapshot_does_not_replace_saved_cards_or_the_bank(self):
        cards = {
            "asOf": "2026-11-04",
            "cards": {(2026, 11): 6_546_300},
            "cardMix": [{"name": "기존", "amount": 1}],
            "cardMixMonth": "2026-10",
        }
        updated = assemble_cashflow(_previous(), _today_bank(), cards, _plans(), nh_tx_docs=[])
        self.assertTrue(updated["cardFallback"])
        self.assertEqual(updated["cashNow"], 88_114_537)
        self.assertEqual(updated["currentMonthCard"], 5_391_204)
        self.assertEqual(updated["cardMix"][0]["name"], "항공사")
        november = next(row for row in updated["rows"] if row["month"] == 11 and row["year"] == 2026)
        self.assertEqual(november["bankIn"], 61_600_000)

    def test_a_deposit_matching_a_plan_is_not_counted_twice(self):
        previous = _previous()
        previous["actuals"][-1]["sales"] = 0
        plans = {"sales": [{"date": "2026-11-30", "supply": 56_000_000, "note": "AX 중도금"}], "expenses": []}
        updated = assemble_cashflow(previous, _today_bank(), None, plans, nh_tx_docs=[])
        november = next(row for row in updated["actuals"] if row["month"] == 11)
        self.assertEqual(november["sales"], 56_000_000)
        forecast = next(row for row in updated["rows"] if row["month"] == 11)
        self.assertEqual(forecast["bankIn"], 61_600_000)
        self.assertNotIn("AX 중도금", [line["name"] for line in forecast["income"]])

    def test_a_quiet_new_month_does_not_erase_history(self):
        previous = _previous()
        previous["actuals"][-1]["bankIn"] = 61_600_000
        previous["actuals"][-1]["bankOut"] = 450_600
        bank = parse_bank_nh(
            {
                "account": "****6481",
                "queriedAt": "2026-12-01T06:40:00+09:00",
                "balance": 88_000_000,
                "available": 88_000_000,
                "transactions": [],
            }
        )
        updated = assemble_cashflow(previous, bank, None, _plans(), deposits_doc=[], nh_tx_docs=[])
        november = next(row for row in updated["actuals"] if row["month"] == 11)
        december = next(row for row in updated["actuals"] if row["month"] == 12)
        self.assertEqual(november["bankIn"], 61_600_000)
        self.assertEqual(november["bankOut"], 450_600)
        self.assertEqual(november["card"], 7_992_038)
        self.assertEqual(december["bankIn"], 0)
        self.assertEqual(december["bankOut"], 0)
        self.assertEqual(updated["cashNow"], 88_000_000)
        self.assertEqual(updated["balances"]["2026-12"], 88_000_000)

    def test_time_deposit_withdrawal_is_not_an_expense_and_returns_at_maturity(self):
        bank = {
            "account": "****6481",
            "queriedAt": "2026-11-26T09:19:05+09:00",
            "balance": 29_172_844,
            "available": 29_172_844,
            "transactions": [
                {
                    "datetime": "2026-11-26T09:19:00+09:00",
                    "deposit": 0,
                    "withdrawal": 50_000_000,
                    "balanceAfter": 29_172_844,
                    "description": "정기예금",
                    "memo": "정기예금 가입 (1년, 만기 2027-11-25)",
                },
                *_today_bank()["transactions"],
            ],
        }
        updated = assemble_cashflow(_previous(), bank, None, _plans(), nh_tx_docs=[])
        self.assertEqual(updated["cashNow"], 29_172_844)
        self.assertEqual(updated["totalFunds"], 79_172_844)
        self.assertEqual(updated["baseExpense"], 5_391_204)
        self.assertEqual(
            updated["deposits"],
            [
                {
                    "principal": 50_000_000,
                    "opened": "2026-11-26",
                    "maturity": "2027-11-25",
                    "note": "정기예금",
                    "rate": 3.63,
                    "grossInterest": 1_815_000,
                    "withholding": 279_510,
                    "netInterest": 1_535_490,
                    "maturityAmount": 51_535_490,
                }
            ],
        )
        november = next(row for row in updated["actuals"] if row["month"] == 11)
        self.assertEqual(november["bankOut"], 450_600)
        self.assertNotIn(50_000_000, [line["amount"] for line in november["bankOutLines"]])
        forecast = next(row for row in updated["rows"] if row["year"] == 2026 and row["month"] == 11)
        self.assertNotIn(50_000_000, [line["amount"] for line in forecast["expense"]])
        matured = next(row for row in updated["rows"] if row["year"] == 2027 and row["month"] == 11)
        self.assertEqual(matured["bankIn"], 51_535_490)
        self.assertEqual(matured["income"][0]["name"], "정기예금")
        self.assertEqual(matured["income"][0]["amount"], 50_000_000)
        self.assertIn("2027-11-25", matured["income"][0]["note"])
        self.assertEqual(matured["income"][1]["name"], "정기예금 이자(세후)")
        self.assertEqual(matured["income"][1]["amount"], 1_535_490)
        self.assertIn("1,815,000", matured["income"][1]["note"])
        self.assertIn("279,510", matured["income"][1]["note"])
        self.assertIn("15.4%", matured["income"][1]["note"])
        self.assertIn("지출이 아닙니다", " ".join(updated["assumptions"]))

    def test_time_deposit_persists_when_the_bank_file_no_longer_lists_it(self):
        previous = _previous()
        previous["deposits"] = [
            {
                "principal": 50_000_000,
                "opened": "2026-11-26",
                "maturity": "2027-11-25",
                "note": "정기예금",
            }
        ]
        bank = parse_bank_nh(
            {
                "account": "****6481",
                "queriedAt": "2026-12-01T06:40:00+09:00",
                "balance": 29_000_000,
                "available": 29_000_000,
                "transactions": [],
            }
        )
        updated = assemble_cashflow(previous, bank, None, _plans(), nh_tx_docs=[])
        self.assertEqual(updated["cashNow"], 29_000_000)
        self.assertEqual(updated["totalFunds"], 79_000_000)
        self.assertEqual(updated["deposits"][0]["principal"], 50_000_000)
        matured = next(row for row in updated["rows"] if row["year"] == 2027 and row["month"] == 11)
        self.assertEqual(matured["bankIn"], 51_535_490)
        self.assertEqual(updated["deposits"][0]["rate"], 3.63)
        self.assertEqual(updated["deposits"][0]["netInterest"], 1_535_490)

    def test_matured_time_deposit_is_not_added_again(self):
        previous = _previous()
        previous["deposits"] = [
            {
                "principal": 50_000_000,
                "opened": "2026-11-26",
                "maturity": "2027-11-25",
                "note": "정기예금",
            }
        ]
        previous["asOf"] = "2027-11-25"
        previous["cashNow"] = 80_000_000
        # forecast_document needs actuals to include the as-of month
        previous["actuals"].append(_month(2027, 11))
        previous["balances"]["2027-11"] = 80_000_000
        updated = forecast_document(previous, {"sales": [], "expenses": []}, nh_tx_docs=[])
        self.assertEqual(updated["deposits"], [])
        self.assertEqual(updated["totalFunds"], 80_000_000)
        november = next(row for row in updated["rows"] if row["year"] == 2027 and row["month"] == 11)
        self.assertEqual(november["bankIn"], 0)

    def test_plan_rebuild_does_not_pull_bank_numbers_from_the_old_statement(self):
        cash = _previous()
        cash["cashNow"] = 123
        cash["asOf"] = "2026-11-20"
        cash["actuals"][-1]["bankIn"] = 10
        updated = forecast_document(cash, _plans(), nh_tx_docs=[])
        self.assertEqual(updated["cashNow"], 123)
        self.assertEqual(updated["actuals"][-1]["bankIn"], 10)
        self.assertNotIn("자비스 숫자로", " ".join(updated["assumptions"]))


class CardCycleTest(unittest.TestCase):
    def _paid_bank(self):
        bank = _today_bank()
        bank["queriedAt"] = "2026-11-26T06:40:00+09:00"
        bank["balance"] = bank["available"] = 79_172_844
        bank["transactions"] += [
            {
                "datetime": "2026-11-25T19:31:00+09:00",
                "deposit": 0,
                "withdrawal": 8_919_693,
                "balanceAfter": 79_172_844,
                "description": "현대카드",
                "memo": "현대카드대금",
            },
            {
                "datetime": "2026-11-25T17:14:00+09:00",
                "deposit": 0,
                "withdrawal": 22_000,
                "balanceAfter": 88_092_537,
                "description": "NH카드",
                "memo": "NH기업카드",
            },
        ]
        return bank

    def test_bill_paid_on_the_25th_closes_the_november_cycle(self):
        cycles = {"cycles": [{"billMonth": "2026-12", "amount": 1_457_638, "asOf": "2026-11-24", "source": "현대카드"}]}
        updated = assemble_cashflow(_previous(), self._paid_bank(), None, _plans(), deposits_doc=[], card_cycles_doc=cycles, card_tx_docs=[], nh_tx_docs=[])
        november = next(row for row in updated["actuals"] if row["month"] == 11)
        self.assertEqual(november["cardPaid"], 9_392_293)
        self.assertEqual(november["cardBillPaid"], 8_941_693)
        by = {item["billMonth"]: item for item in updated["cardCycles"]}
        self.assertEqual(by["2026-11"]["amount"], 9_370_293)
        self.assertEqual(by["2026-11"]["status"], "실제")
        self.assertEqual(by["2026-11"]["from"], "2026-10-06")
        self.assertEqual(by["2026-11"]["to"], "2026-11-05")
        # Later months: Aug, Sep, Oct bills (November, the current month, excluded).
        # 11월 통장 카드출금 9,392,293원 중 NH기업카드 22,000원은 농협 카드대금이다.
        self.assertEqual(updated["hyundaiCard"], 9_370_293)
        self.assertEqual(updated["nhCard"], 22_000)
        self.assertEqual(updated["baseExpense"], 5_391_204)
        self.assertEqual(updated["currentMonthCard"], 9_392_293)
        self.assertEqual(updated["nextMonthCard"], 5_391_204)
        december = next(row for row in updated["rows"] if (row["year"], row["month"]) == (2026, 12))
        self.assertEqual(december["card"], 5_391_204)
        self.assertEqual(updated["cardCycleUsage"][0]["billMonth"], "2026-12")
        self.assertIn("전월 6일부터 당월 5일까지", " ".join(updated["assumptions"]))

    def test_newer_cycle_usage_wins_and_jobis_cycles_are_kept_through_an_outage(self):
        cards = {
            "asOf": "2026-11-28",
            "cards": {(2026, 11): 8_100_000},
            "cardMix": [{"name": "항공", "amount": 8_100_000}],
            "cardMixMonth": "2026-10",
            "cycles": {(2026, 11): 6_600_000, (2026, 12): 2_000_000},
        }
        cycles = {"cycles": [{"billMonth": "2026-12", "amount": 1_457_638, "asOf": "2026-11-24", "source": "현대카드"}]}
        updated = assemble_cashflow(_previous(), self._paid_bank(), cards, _plans(), deposits_doc=[], card_cycles_doc=cycles, card_tx_docs=[], nh_tx_docs=[])
        usage = {item["billMonth"]: item for item in updated["cardCycleUsage"]}
        self.assertEqual(usage["2026-12"]["amount"], 2_000_000)
        self.assertFalse(usage["2026-12"]["complete"])
        self.assertTrue(usage["2026-11"]["complete"])
        # The bank bill beats Jobis usage for a month already paid.
        by = {item["billMonth"]: item for item in updated["cardCycles"]}
        self.assertEqual(by["2026-11"]["amount"], 9_370_293)

        later = self._paid_bank()
        later["queriedAt"] = "2026-11-27T06:40:00+09:00"
        again = assemble_cashflow(updated, later, None, _plans(), deposits_doc=[], card_cycles_doc=cycles, card_tx_docs=[], nh_tx_docs=[])
        usage = {item["billMonth"]: item for item in again["cardCycleUsage"]}
        self.assertEqual(usage["2026-12"]["amount"], 2_000_000)

    def test_card_usage_file_sums_the_cycle_from_the_6th(self):
        from refresh_jobis import _card_tx_cycle_usage

        doc = {
            "source": "현대카드 매출내역",
            "card": "****4200",
            "coverage": {"from": "2026-11-01", "to": "2026-11-30"},
            "transactions": [
                {"date": "2026-11-02", "amount": 6_091_600},
                {"date": "2026-11-06", "amount": 51_200},
                {"date": "2026-11-07", "amount": 100_000},
                {"date": "2026-11-20", "amount": -30_000},
                {"date": "2026-11-30", "amount": 5_000},
            ],
        }
        rows = _card_tx_cycle_usage([doc])
        # 11/02 belongs to the 11/25 bill, whose cycle starts 10/06 before the file: not reported.
        self.assertEqual([row["billMonth"] for row in rows], ["2026-12"])
        self.assertEqual(rows[0]["amount"], 51_200 + 75_000)
        self.assertEqual(rows[0]["asOf"], "2026-11-30")
        self.assertFalse(rows[0]["complete"])

        cancel = {"date": "2026-11-20", "time": "10:00:00", "merchant": "중복", "amount": -30_000}
        later = {
            "source": "현대카드 매출내역 12월",
            "coverage": {"from": "2026-11-08", "to": "2026-12-05"},
            "transactions": [
                cancel,
                {"date": "2026-12-01", "time": "12:00:00", "merchant": "신규", "amount": 50_000},
            ],
        }
        # The overlapping 11/20 cancellation is counted once; 12/01 fills the cycle through 12/05.
        # Coverage 11/01-11/30 plus 11/08-12/05 is contiguous, so the cycle is complete.
        first = {**doc, "transactions": [item for item in doc["transactions"] if item.get("date") != "2026-11-20"] + [cancel]}
        merged = _card_tx_cycle_usage([first, later])
        self.assertEqual(merged[0]["amount"], 51_200 + 75_000 + 50_000)
        self.assertEqual(merged[0]["asOf"], "2026-12-05")
        self.assertTrue(merged[0]["complete"])
        self.assertIn("합산", merged[0]["source"])

    def test_committed_card_file_sets_the_december_bill_on_every_refresh(self):
        for name in ("card_tx_2026-11.json", "card_tx_2026-12.json", "card_tx_2026-12-14.json", "card_tx_2026-12-29.json"):
            path = ROOT / "data" / name
            tx = json.loads(path.read_text(encoding="utf-8"))
            self.assertRegex(tx["card"], r"^\*{4}\d{4}$")
            raw = path.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"\d{4}-\d{4}-\d{4}", raw))
        previous = _previous()
        previous["actuals"][-1].update(bankOut=9_392_293, cardPaid=9_392_293, cardBillPaid=8_941_693)
        previous["actuals"][-2]["cardPaid"] = 3_088_141
        # An older max(average, usage) value saved earlier must not win.
        previous["cardCycleUsage"] = [
            {"billMonth": "2026-12", "amount": 1_457_638, "asOf": "2026-11-24", "complete": False, "source": "old"}
        ]
        bank = parse_bank_nh(
            {
                "account": "****6481",
                "queriedAt": "2026-12-07T06:37:00+09:00",
                "balance": 29_206_082,
                "available": 29_206_082,
                "transactions": [],
            }
        )
        updated = assemble_cashflow(previous, bank, None, _plans(), deposits_doc=[], card_cycles_doc=[], nh_tx_docs=[])
        # 12/05 GS25 16,400 added and 11/29 이니시스 취소 34,047 removed from the 12/25 bill.
        self.assertEqual(updated["currentMonthCard"], 2_448_281)
        by = {item["billMonth"]: item for item in updated["cardCycles"]}
        self.assertEqual(by["2026-12"]["status"], "확정")
        self.assertEqual(by["2026-12"]["to"], "2026-12-05")
        self.assertIn("12/05", by["2026-12"]["source"])
        december = next(row for row in updated["rows"] if (row["year"], row["month"]) == (2026, 12))
        self.assertEqual(december["card"], 2_448_281)
        usage = {item["billMonth"]: item for item in updated["cardCycleUsage"] if item.get("issuer", "hyundai") != "nh"}
        # 12/15~12/29 승인에서 취소 세 건을 뺀 2,724,764원을 더합니다.
        self.assertEqual(usage["2027-01"]["amount"], 5_524_160)
        self.assertEqual(usage["2027-01"]["asOf"], "2026-12-29")
        self.assertFalse(usage["2027-01"]["complete"])
        january = next(item for item in updated["cardCycles"] if item["billMonth"] == "2027-01" and item.get("issuer") == "hyundai")
        self.assertEqual(january["status"], "예상")
        self.assertEqual(january["usedSoFar"], 5_524_160)
        self.assertEqual(january["usedAsOf"], "2026-12-29")
        self.assertFalse(any(item["category"] == "미분류" and "쿠팡" in item["merchant"] for item in updated["cardMixLines"]))
        coupang = next(item for item in updated["cardMix"] if item["name"] == "쿠팡")
        self.assertEqual(coupang["amount"], sum(item["amount"] for item in updated["cardMixLines"] if item["category"] == "쿠팡"))
        self.assertFalse(any(item["category"] == "미분류" and "우아한형제들" in item["merchant"] for item in updated["cardMixLines"]))
        woowa = next(item for item in updated["cardMix"] if item["name"] == "우아한형제들")
        self.assertEqual(woowa["amount"], sum(item["amount"] for item in updated["cardMixLines"] if item["category"] == "우아한형제들"))

    def test_nh_one_off_total_uses_billed_amount_including_fees(self):
        from refresh_jobis import _one_off_total

        self.assertEqual(
            _one_off_total(
                {
                    "transactions": [
                        {"merchant": "일상", "amount": 100_000, "fee": 1_000},
                        {"merchant": "AIRBNB", "amount": 1_076_684, "oneOff": True},
                        {"merchant": "AIRBNB", "amount": 926_142, "oneOff": True},
                    ]
                }
            ),
            2_002_826,
        )

    def test_hyundai_glob_does_not_read_nh_statement_files(self):

        from refresh_jobis import load_card_transactions, load_nh_card_transactions

        for doc in load_card_transactions():
            self.assertNotEqual(doc.get("issuer"), "nh")
            self.assertNotIn("농협카드", str(doc.get("source") or ""))
        nh = load_nh_card_transactions()
        self.assertTrue(nh)
        self.assertEqual(nh[0]["issuer"], "nh")
        self.assertEqual(nh[0]["amount"], 2_356_726)
        self.assertEqual(nh[0]["card"], "M973")
        raw = (ROOT / "data" / "card_tx_nh_2026-12.json").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"\d{4}-\d{4}-\d{4}", raw))
        self.assertNotIn("301-", raw)

    def test_nh_statement_file_is_added_to_the_december_bill(self):
        from refresh_jobis import load_nh_card_transactions

        previous = _previous()
        previous["actuals"][-1].update(bankOut=9_392_293, cardPaid=9_392_293, cardBillPaid=8_941_693)
        previous["actuals"][-2]["cardPaid"] = 3_088_141
        previous["cardCycleUsage"] = []
        bank = parse_bank_nh(
            {
                "account": "****6481",
                "queriedAt": "2026-12-07T06:37:00+09:00",
                "balance": 29_206_082,
                "available": 29_206_082,
                "transactions": [],
            }
        )
        updated = assemble_cashflow(
            previous,
            bank,
            None,
            _plans(),
            deposits_doc=[],
            card_cycles_doc=[],
            nh_tx_docs=load_nh_card_transactions(),
        )
        self.assertEqual(updated["hyundaiCard"], 2_448_281)
        self.assertEqual(updated["nhCard"], 2_356_726)
        self.assertEqual(updated["currentMonthCard"], 4_805_007)
        # AIRBNB 런던 두 건(수수료 포함 2,002,826)은 일회성이라 이후 달 예상에서 뺍니다.
        self.assertEqual(updated["nhBase"], 353_900)
        december = next(row for row in updated["rows"] if (row["year"], row["month"]) == (2026, 12))
        self.assertEqual(
            next(line for line in december["expense"] if line["name"] == "농협 카드대금")["amount"],
            2_356_726,
        )
        self.assertIn("28일 출금", next(line for line in december["expense"] if line["name"] == "농협 카드대금")["note"])

    def test_jobis_card_approvals_are_bucketed_by_billing_cycle(self):
        from jobis_client import _billing_month

        self.assertEqual(_billing_month(date(2026, 11, 5)), (2026, 11))
        self.assertEqual(_billing_month(date(2026, 11, 6)), (2026, 12))
        self.assertEqual(_billing_month(date(2026, 12, 6)), (2027, 1))


class JobisOutageTest(unittest.TestCase):
    def test_empty_dashboard_body_does_not_fail_the_card_fetch(self):
        class Down(JobisClient):
            def __init__(self, email, password):
                self.email = email

            def login(self):
                return None

            def snapshot(self, today):
                json.loads("")

        with patch.dict(os.environ, {"JOBIS_EMAIL": "owner@example.com", "JOBIS_PASSWORD": "secret"}), patch(
            "refresh_jobis.JobisClient", Down
        ):
            self.assertIsNone(fetch_jobis_cards(date(2026, 11, 25)))

    def test_missing_credentials_keep_the_saved_cards(self):
        with patch.dict(os.environ, {"JOBIS_EMAIL": "", "JOBIS_PASSWORD": ""}):
            self.assertIsNone(fetch_jobis_cards(date(2026, 11, 25)))


if __name__ == "__main__":
    unittest.main()
