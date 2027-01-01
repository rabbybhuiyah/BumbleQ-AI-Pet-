"""The reminder 5 minutes before each salat."""
from datetime import date, datetime

from pet import salat


class _Today:
    @staticmethod
    def today():
        return date(2027, 1, 1)


def test_due_names_the_prayer_five_minutes_before(tmp_path, monkeypatch):
    f = tmp_path / "salat.json"
    f.write_text('{"date": "2027-01-01", "Fajr": "05:15", "Dhuhr": "12:00", "Asr": "15:30", '
                 '"Maghrib": "17:30", "Isha": "19:00"}')
    monkeypatch.setattr(salat, "date", _Today)
    s = salat.Salat(f)
    assert s.due(datetime(2027, 1, 1, 5, 9)) == ""        # more than five minutes before
    assert s.due(datetime(2027, 1, 1, 5, 10)) == "Fajr"    # five minutes before
    assert s.due(datetime(2027, 1, 1, 5, 14, 59)) == "Fajr"
    assert s.due(datetime(2027, 1, 1, 5, 15)) == ""        # the time itself is past the reminder window
    s.done("Fajr")
    assert s.due(datetime(2027, 1, 1, 5, 12)) == ""        # already announced today
    assert s.due(datetime(2027, 1, 1, 11, 56)) == "Dhuhr"  # the next prayer
