from __future__ import annotations

import gzip
import io
import zipfile
from datetime import date, timedelta
from decimal import Decimal

import pytest
from app.data_providers.base import InstrumentRecord
from app.services.market_universe import (
    BROAD_PRESETS,
    INDEX_PRESETS,
    SECTORAL_PRESETS,
    IndexMember,
    ListedSecurity,
    MiiSecurity,
    Trade,
    UniverseSourceError,
    constituent_url,
    derived_industries,
    parse_bhavcopy,
    parse_index_constituents,
    parse_main_board,
    parse_mii_security,
    select_nse2000,
)


def _instrument(symbol: str, isin: str) -> InstrumentRecord:
    return InstrumentRecord(
        provider="UPSTOX",
        instrument_key=f"NSE_EQ|{isin}",
        exchange="NSE",
        segment="NSE_EQ",
        symbol=symbol,
        name=symbol,
        instrument_type="EQ",
        isin=isin,
    )


def test_catalog_matches_official_supported_directories() -> None:
    assert len(BROAD_PRESETS) == 22
    assert len(SECTORAL_PRESETS) == 33
    assert len(INDEX_PRESETS) == len({item.slug for item in INDEX_PRESETS}) == 55
    assert "Nifty REITs & Realty" not in {item.name for item in INDEX_PRESETS}
    assert {"Nifty Metal", "Nifty Smallcap 500", "Nifty India FPI 150"} <= {
        item.name for item in INDEX_PRESETS
    }


def test_official_csv_parsers_fail_closed_and_keep_industry() -> None:
    main = parse_main_board(
        b"SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING,ISIN NUMBER\n"
        b"ACME,Acme Ltd,EQ,06-OCT-2025,INE000A01001\n"
    )
    assert main[0] == ListedSecurity("ACME", "Acme Ltd", "EQ", "INE000A01001", date(2025, 10, 6))

    mii_csv = (
        b"TckrSymb,SctySrs,ISIN,ElgbltyNrmlMkt,DelFlg\n"
        b"ACME,EQ,INE000A01001,1,N\nOLD,EQ,INE000A01002,0,N\n"
    )
    mii = parse_mii_security(gzip.compress(mii_csv))
    assert [item.normal_market_eligible for item in mii] == [True, False]

    index = parse_index_constituents(
        b"Company Name,Industry,Symbol,Series,ISIN Code\n"
        b"Acme Ltd,Textiles,ACME,EQ,INE000A01001\n"
        b"Dummy,Textiles,DUMMYACME,EQ,DUMMY0000001\n"
    )
    assert index == (IndexMember("ACME", "Acme Ltd", "Textiles", "INE000A01001"),)
    with pytest.raises(UniverseSourceError, match="required CSV"):
        parse_index_constituents(b"Company Name\nAcme Ltd\n")


def test_constituent_link_is_discovered_but_cannot_leave_official_directory() -> None:
    page = b'<a id="exportArchives" href="/IndexConstituent/ind_niftyMetallist.csv">x</a>'
    assert constituent_url(page, "page") == (
        "https://www.niftyindices.com/IndexConstituent/ind_niftyMetallist.csv"
    )
    with pytest.raises(UniverseSourceError, match="no constituent"):
        constituent_url(
            b'<a id="exportArchives" href="https://attacker.test/list.csv">x</a>', "page"
        )


def test_bhavcopy_parser_validates_archive_and_session() -> None:
    csv_bytes = (
        b"TradDt,TckrSymb,SctySrs,ClsPric,TtlTradgVol,TtlTrfVal\n2026-09-09,ACME,EQ,10.00,50,500\n"
    )
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("bhav.csv", csv_bytes)
    trades = parse_bhavcopy(output.getvalue(), date(2026, 9, 9))
    assert trades[0].close == Decimal("10.00")
    with pytest.raises(UniverseSourceError, match="requested session"):
        parse_bhavcopy(output.getvalue(), date(2026, 9, 8))


def test_nse2000_selection_filters_and_ranks_deterministically() -> None:
    as_of = date(2026, 9, 9)
    sessions = [as_of - timedelta(days=offset) for offset in range(19, -1, -1)]
    securities = (
        ListedSecurity("TOTAL", "Total", "EQ", "INE000A01001", date(2020, 1, 1)),
        ListedSecurity("IPO", "IPO", "EQ", "INE000A01002", as_of - timedelta(days=5)),
        ListedSecurity("LIQUID", "Liquid", "EQ", "INE000A01003", date(2020, 1, 1)),
        ListedSecurity("CHEAP", "Cheap", "EQ", "INE000A01004", date(2020, 1, 1)),
        ListedSecurity("SME", "SME", "SM", "INE000A01005", date(2020, 1, 1)),
    )
    mii = tuple(MiiSecurity(item.symbol, item.series, item.isin, True) for item in securities)
    instruments = tuple(_instrument(item.symbol, item.isin) for item in securities)
    copies = []
    for session in sessions:
        copies.append(
            (
                Trade(session, "TOTAL", "EQ", Decimal("20"), Decimal("1"), Decimal("1")),
                Trade(session, "LIQUID", "EQ", Decimal("30"), Decimal("10"), Decimal("1000")),
                Trade(session, "CHEAP", "EQ", Decimal("9.99"), Decimal("100"), Decimal("10000")),
                *(
                    (Trade(session, "IPO", "EQ", Decimal("10"), Decimal("1"), Decimal("50")),)
                    if session >= as_of - timedelta(days=5)
                    else ()
                ),
            )
        )

    selected = select_nse2000(
        securities,
        mii,
        tuple(reversed(copies)),
        instruments,
        total_market_isins={"INE000A01001"},
        important_isins={"INE000A01001", "INELIGIBLE"},
        as_of=as_of,
        target=3,
    )
    assert [(item.symbol, item.priority) for item in selected.members] == [
        ("TOTAL", "total_market"),
        ("IPO", "recent_listing"),
        ("LIQUID", "liquidity"),
    ]
    assert selected.members[1].average_traded_value == Decimal("50")
    assert {item.symbol: item.reason for item in selected.rejected} == {"CHEAP": "close_below_10"}


def test_derived_industries_only_include_eligible_company_isins() -> None:
    members = (
        IndexMember("WEAVE", "Weave", "Textiles", "INE000A01001"),
        IndexMember("SPIN", "Spin", "Textiles", "INE000A01002"),
        IndexMember("ORE", "Ore", "Metals & Minerals", "INE000A01003"),
        IndexMember("UNKNOWN", "Unknown", "", "INE000A01004"),
    )
    groups = derived_industries(members, {"INE000A01001", "INE000A01003"})
    assert list(groups) == ["Metals & Minerals", "Textiles"]
    assert [member.symbol for member in groups["Textiles"]] == ["WEAVE"]
