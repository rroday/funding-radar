from datetime import date

import pytest

from radar.deadlines import find_deadline

TODAY = date(2026, 12, 29)


@pytest.mark.parametrize("text,expected", [
    ("Closing date for applications (for 2027 awards): 30 October 2026", ("passed", "2026-10-30")),
    ("Application deadline: 29 May 2027", ("open", "2027-05-29")),
    ("Søknadsfrist: 15. januar 2027. Man kan søke fra 1. desember", ("open", "2027-01-15")),
    ("Deadline: 1 February", ("open", "2027-02-01")),
    ("Applications due February 5, 2027 (for travel after March 22, 2027)", ("open", "2027-02-05")),
    ("Deadline 2027-03-01", ("open", "2027-03-01")),
    ("Frist: 15.01.2027", ("open", "2027-01-15")),
    ("Deadline for abstracts 1 March 2027. Conference 10-12 June 2027", ("open", "2027-03-01")),
    ("Deadlines: 5 February 2027, 07 May 2027, 06 August 2027", ("open", "2027-02-05")),
])
def test_deadlines(text, expected):
    d = find_deadline(text, TODAY)
    assert (d.status, d.date.isoformat()) == expected


def test_no_cue_no_deadline():
    assert find_deadline("The conference runs 5 May 2027 in Tromsø.", TODAY) is None


def test_recurring_flag():
    assert find_deadline("Deadline: 1 February", TODAY).recurring


from radar.details import extract, find_amount


@pytest.mark.parametrize("text,expected", [
    ("The scheme offers awards of up to £2,000 to support small projects.", "up to £2,000"),
    ("Stipends are generally between 4500 and 6500 NOK.", "4500–6500 NOK"),
    ("You may apply for a travel grant of NOK 35 000 for participation.", "NOK 35 000"),
    ("Funding: up to EUR 2500 per grant", "up to EUR 2500"),
    ("Founded in 1883, the society met in 2026.", ""),
])
def test_amounts(text, expected):
    assert find_amount(text) == expected


def test_flags_and_eligibility():
    d = extract("Open to early-career researchers. Applicants must be BOU members. "
                "Applicants from UK-based institutions only. Deadline: 5 January 2027.", None, TODAY)
    assert d.deadline == "2027-01-05" and d.deadline_status == "open"
    assert "members only" in d.flags and "UK-based only" in d.flags
    assert d.eligibility.startswith("Open to early-career researchers")
