"""Times in the owner's own words, such as "tomorrow" or "by Friday at 5", read by code so that no AI has to work out a date."""

import re
from datetime import datetime, timedelta

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "a couple of": 2, "three": 3, "a few": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "ten": 10}
MORNING, EVENING = 10, 19  # when a day without a time begins, and when it is fair to ask if it is done
PART = {"morning": 10, "afternoon": 15, "evening": 19, "night": 20}
_COUNT = "|".join(sorted(NUMBERS, key=len, reverse=True))
_DAY = (rf"(?:day after tomorrow|tomorrow|tonight|today|this (?:morning|afternoon|evening|weekend|week)|next week|(?:this |next |coming )?(?:{'|'.join(DAYS)})"
        rf"|(?:the |this |next )?weekend|in (?:\d{{1,2}}|{_COUNT}) (?:minutes?|hours?|days?|weeks?))")
_CLOCK = r"(?:(?:at|by|around|before|after) )?(?:\d{1,2}(?::\d\d)? ?(?:am|pm)|\d{1,2}:\d\d|noon|midnight)|at \d{1,2}"
WHEN = re.compile(rf"\b(?:(?:by|on|before|until|sometime|first thing|later) )*(?P<day>{_DAY})(?:,? (?P<part>morning|afternoon|evening|night))?(?:,? (?P<clock>{_CLOCK}))?\b"
                  rf"|\b(?P<clock2>{_CLOCK})(?:,? (?P<day2>{_DAY})(?: (?P<part2>morning|afternoon|evening|night))?)?\b", re.IGNORECASE)


def _clock(text: str | None, hour: int) -> tuple[int, int]:
    """The hour and minute, or `hour` if none was said. A bare "5" means the afternoon."""
    found = re.search(r"(\d{1,2})(?::(\d\d))? ?(am|pm)?|noon|midnight", text or "", re.IGNORECASE)
    if not found:
        return hour, 0
    if not found[1]:
        return (12, 0) if found[0].lower() == "noon" else (23, 59)
    at, minute, half = int(found[1]), int(found[2] or 0), (found[3] or "").lower()
    if half == "pm" and at < 12 or not half and not found[2] and 1 <= at <= 7:
        at += 12
    elif half == "am" and at == 12:
        at = 0
    return (at, minute) if at < 24 and minute < 60 else (hour, 0)


def read(text: str, now: datetime, end: bool = False) -> tuple[datetime | None, str]:
    """The moment this names, if it is still ahead, and the text without those words. With `end`, a day or week without a time means when it is over."""
    found = WHEN.search(text)
    if not found:
        return None, text
    day, part = (found["day"] or found["day2"] or "today").lower(), (found["part"] or found["part2"] or "").lower()
    clock, hour = found["clock"] or found["clock2"], PART.get(part, EVENING if end else MORNING)
    left = " ".join(f"{text[:found.start()]} {text[found.end():]}".split())
    left = re.sub(r" ([.,;:!?])", r"\1", left).strip(" ,;:-")
    if ahead := re.fullmatch(rf"in (\d+|{_COUNT}) (minute|hour|day|week)s?", day):
        count = int(ahead[1]) if ahead[1].isdigit() else NUMBERS[ahead[1]]
        moment = now + timedelta(**{f"{ahead[2]}s": count})
        return (moment if ahead[2] in ("minute", "hour") else _at(moment, clock, hour)), left
    days = 0
    if day == "day after tomorrow":
        days = 2
    elif day == "tomorrow":
        days = 1
    elif day == "tonight":
        hour = PART["night"]
    elif day.startswith("this ") and day[5:] in PART:
        hour = PART[day[5:]]
    elif day == "today":
        hour = PART.get(part, 18)
    elif day == "this week":
        days = max(0, 4 - now.weekday())  # its Friday
    elif day == "next week":
        days = 7 - now.weekday() + (4 if end else 0)  # its Friday, once it is nearly over
    elif "weekend" in day:
        days = (5 - now.weekday()) % 7 if now.weekday() != 6 else 0
        days += end and now.weekday() != 6
    else:
        days = (DAYS.index(day.split()[-1]) - now.weekday()) % 7 or 7
        if day.startswith("next ") and days < 7 and now.weekday() + days < 7:
            days += 7  # "next Friday", said on a Monday
    moment = _at(now + timedelta(days=days), clock, hour)
    if moment <= now:
        if clock and not (found["day"] or found["day2"]):
            moment += timedelta(days=1)  # "at 9", said at ten
        elif moment.date() == now.date():
            moment = now + timedelta(hours=2)
    return moment, left


def _at(day: datetime, clock: str | None, hour: int) -> datetime:
    hour, minute = _clock(clock, hour)
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0)


def morning_after(now: datetime) -> datetime:
    return _at(now + timedelta(days=1), None, MORNING)


def evening_after(now: datetime) -> datetime:
    return _at(now + timedelta(days=1), None, EVENING)
