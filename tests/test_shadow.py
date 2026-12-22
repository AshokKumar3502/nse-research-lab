from papertrade import shadow


def row(**k):
    base = dict(personCategory="Promoters", acqMode="Market Purchase", tdpTransactionType="Buy",
                secType="Equity Shares", symbol="X", date="05-Mar-2024 21:10", secVal="6000000")
    return dict(base, **k)


def test_promoter_buys_sums_per_broadcast_day_and_filters():
    rows = [row(), row(personCategory="Promoter Group"), row(acqMode="ESOP"), row(tdpTransactionType="Sell"),
            row(personCategory="Director"), row(date="06-Mar-2024 10:00"), row(secVal=None)]
    ev = shadow.promoter_buys(rows).set_index("bdate")
    assert abs(ev.loc["2024-03-05", "cr"] - 1.2) < 1e-9      # two Rs 60 lakh buys on one broadcast day
    assert abs(ev.loc["2024-03-06", "cr"] - 0.6) < 1e-9
