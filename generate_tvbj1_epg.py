from datetime import date, datetime, timedelta, timezone
import re
import time
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

import requests

CHANNEL_ID = "TVB"
CHANNEL_NAME = "TVB"
FEED_ID = "e10f2a7f-ecf7-4c17-be6e-3fc59ef5da4e"
URL_TEMPLATE = f"https://tvbsvodassets.tv2zcdn2.com/epgv2/{FEED_ID}_{{date}}.json"
TZ = timezone(timedelta(hours=-7))
DAYS_AHEAD = 7
REQUEST_DELAY_SEC = 1.0
OUTPUT_FILE = "tvbj1_epg.xml"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
}


def format_xmltv_dt(dt: datetime) -> str:
    return dt.strftime("%Y%m%d%H%M%S %z")


def parse_program_dt(
    prog: dict, ms_key: str, utc_key: str, tz: ZoneInfo
) -> datetime | None:
    ms_val = prog.get(ms_key)
    if isinstance(ms_val, (int, float)) and ms_val > 0:
        return datetime.fromtimestamp(ms_val / 1000.0, tz=timezone.utc).astimezone(tz)

    utc_str = prog.get(utc_key)
    if isinstance(utc_str, str) and utc_str.strip():
        parsed_utc = datetime.strptime(utc_str.strip(), "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=timezone.utc
        )
        return parsed_utc.astimezone(tz)

    return None


def fetch_tvbj1_slots(session: requests.Session) -> list[tuple[datetime, datetime, str, str]]:
    today_local = datetime.now(TZ).date()
    all_slots: list[tuple[datetime, datetime, str, str]] = []

    for offset in range(-1, DAYS_AHEAD):
        target_date: date = today_local + timedelta(days=offset)
        url = URL_TEMPLATE.format(date=target_date.isoformat())
        if offset > -1:
            time.sleep(REQUEST_DELAY_SEC)

        try:
            resp = session.get(url, headers=HEADERS, timeout=20)
            if resp.status_code == 404:
                continue
            resp.raise_for_status()
            payload = resp.json()
        except (requests.RequestException, ValueError) as exc:
            print(f"Warning: failed fetching/parsing {url}: {exc}")
            continue

        programs = payload.get("programs") if isinstance(payload, dict) else []
        if not isinstance(programs, list):
            continue

        for prog in programs:
            if not isinstance(prog, dict):
                continue
            start_dt = parse_program_dt(prog, "start_date", "start_date_utc", TZ)
            stop_dt = parse_program_dt(prog, "end_date", "end_date_utc", TZ)
            if not start_dt:
                continue
            if not stop_dt or stop_dt <= start_dt:
                stop_dt = start_dt + timedelta(minutes=30)

            zh_title = (prog.get("title") or "").strip()
            en_title = (prog.get("description") or "").strip()
            title = zh_title or en_title
            desc = en_title if (zh_title and en_title and en_title != zh_title) else ""
            if not title:
                continue

            all_slots.append((start_dt, stop_dt, title, desc))

    deduped = {slot[0]: slot for slot in all_slots}
    return sorted(deduped.values(), key=lambda item: item[0])


def build_xmltv(slots: list[tuple[datetime, datetime, str, str]]) -> ET.ElementTree:
    tv = ET.Element(
        "tv",
        {
            "generator-info-name": "TVBJ1-Standalone-EPG",
            "source-info-url": "https://www.tvbanywhereplusna.com/zap/tvbfeicui-hetai-tvbj1?menu_item=live-channel",
        },
    )

    channel_el = ET.SubElement(tv, "channel", {"id": CHANNEL_ID})
    dn_el = ET.SubElement(channel_el, "display-name")
    dn_el.text = CHANNEL_NAME

    for start_dt, stop_dt, title, desc in slots:
        prog_el = ET.SubElement(
            tv,
            "programme",
            {
                "start": format_xmltv_dt(start_dt),
                "stop": format_xmltv_dt(stop_dt),
                "channel": CHANNEL_ID,
            },
        )
        title_lang = "zh" if re.search(r"[\u4e00-\u9fff]", title) else "en"
        title_el = ET.SubElement(prog_el, "title", {"lang": title_lang})
        title_el.text = title
        if desc:
            desc_el = ET.SubElement(prog_el, "desc", {"lang": "en"})
            desc_el.text = desc

    return ET.ElementTree(tv)


def main():
    with requests.Session() as session:
        slots = fetch_tvbj1_slots(session)

    if not slots:
        raise RuntimeError("No TVBJ1 schedule rows parsed from JSON feed.")

    tree = build_xmltv(slots)
    ET.indent(tree, space="  ")
    tree.write(OUTPUT_FILE, encoding="utf-8", xml_declaration=True)
    print(f"Wrote {len(slots)} programmes to {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
