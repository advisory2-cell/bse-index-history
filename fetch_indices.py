#!/usr/bin/env python3
"""Keep one CSV of daily closes per BSE index, from BSE's public index-archive service.

The first run (or --full) downloads everything from 1 Jan 2000 in yearly pieces. Later runs fetch the last
20 days again and merge them in, so a day missed by one run is filled by the next. Indices that started after
2000 simply begin on their first published day.

Output: data/<KEY>.csv (date,close) and data/status.json (what each run got, and any errors).
"""
import csv
import datetime as dt
import json
import re
import sys
import time
from pathlib import Path

import requests

API = 'https://api.bseindia.com/BseIndiaAPI/api'
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
    'Accept': 'application/json, text/plain, */*',
    'Accept-Language': 'en-US,en;q=0.5',
    'Origin': 'https://www.bseindia.com',
    'Referer': 'https://www.bseindia.com/',
}
START = dt.date(2000, 1, 1)
DATA = Path(__file__).resolve().parent / 'data'
# File key -> names BSE has used for the index (newest first). The live list from BSE is checked each run.
INDICES = {
    'BSE500': ['BSE 500', 'S&P BSE 500'],
    'BSE100': ['BSE 100', 'S&P BSE 100'],
    'BSE150MIDCAP': ['BSE 150 MidCap Index', 'BSE 150 MidCap', 'S&P BSE 150 MidCap Index'],
    'BSE250SMALLCAP': ['BSE 250 SmallCap Index', 'BSE 250 SmallCap', 'S&P BSE 250 SmallCap Index'],
    'BSEFINSERV': ['BSE Financial Services', 'S&P BSE Financial Services', 'BSE Finance', 'S&P BSE Finance'],
}
LOG = []


def log(msg):
    print(msg, flush=True)
    LOG.append(msg)


def norm(s):
    s = str(s).upper().replace('S&P', ' ')
    s = re.sub(r'\bINDEX\b', ' ', s)
    return re.sub(r'[^A-Z0-9]', '', s)


session = requests.Session()
session.headers.update(HEADERS)


def get(url, params=None, tries=3):
    for i in range(tries):
        try:
            r = session.get(url, params=params, timeout=60)
            if r.status_code == 200:
                return r
            log(f'  HTTP {r.status_code} for {r.url[:160]}')
        except requests.RequestException as e:
            log(f'  network error: {e}')
        time.sleep(4 * (i + 1))
    return None


def index_names():
    r = get(f'{API}/FillddlIndex/w', params={'fmdt': '', 'todt': ''})
    if not r:
        return []
    try:
        payload = r.json()
    except ValueError:
        log('  index list was not JSON: ' + r.text[:160].replace('\n', ' '))
        return []
    names = set()

    def walk(o):
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str) and o.strip():
            names.add(o.strip())

    walk(payload)
    return sorted(names)


DATE_FORMATS = ('%d-%B-%Y', '%d-%b-%Y', '%d/%m/%Y', '%d-%m-%Y', '%Y-%m-%d', '%d %b %Y', '%d %B %Y', '%d-%b-%y', '%d/%m/%y')


def pdate(s):
    s = str(s).strip()
    for f in DATE_FORMATS:
        try:
            return dt.datetime.strptime(s, f).date()
        except ValueError:
            pass
    return None


def pnum(s):
    try:
        return float(str(s).replace(',', '').strip())
    except ValueError:
        return None


def parse_csv(text):
    rows = list(csv.reader(text.splitlines()))
    hi = next((i for i, r in enumerate(rows[:15]) if any('date' in c.lower() for c in r) and any('close' in c.lower() for c in r)), None)
    if hi is None:
        return {}
    head = [c.strip().lower() for c in rows[hi]]
    di = next(i for i, c in enumerate(head) if 'date' in c)
    ci = next(i for i, c in enumerate(head) if 'close' in c)
    out = {}
    for r in rows[hi + 1:]:
        if len(r) <= max(di, ci):
            continue
        d, c = pdate(r[di]), pnum(r[ci])
        if d and c and c > 0:
            out[d] = c
    return out


def fetch(name, a, b):
    r = get(f'{API}/ProduceCSVForDate/w', params={
        'strIndex': name, 'dtFromDate': a.strftime('%d/%m/%Y'), 'dtToDate': b.strftime('%d/%m/%Y'), 'period': 'D'})
    if r is None:
        return None
    data = parse_csv(r.text)
    if not data and len([ln for ln in r.text.splitlines() if ln.strip()]) > 1:
        log(f'  {name} {a}..{b}: reply had no dates and closes: {r.text[:120]!r}')
    return data


def load(key):
    p = DATA / f'{key}.csv'
    if not p.exists():
        return {}
    out = {}
    with p.open() as f:
        for row in csv.DictReader(f):
            d, c = pdate(row['date']), pnum(row['close'])
            if d and c:
                out[d] = c
    return out


def save(key, data):
    DATA.mkdir(exist_ok=True)
    with (DATA / f'{key}.csv').open('w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['date', 'close'])
        for d in sorted(data):
            w.writerow([d.isoformat(), f'{data[d]:.2f}'])


def jumps(data):
    ds = sorted(data)
    return [(b, round((data[b] / data[a] - 1) * 100, 1)) for a, b in zip(ds, ds[1:]) if abs(data[b] / data[a] - 1) > 0.15]


def main():
    full = '--full' in sys.argv
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30)))
    today = now.date()
    sp = DATA / 'status.json'
    status = json.loads(sp.read_text()) if sp.exists() else {}
    status.setdefault('indices', {})
    names = index_names()
    log(f'BSE index list: {len(names)} names')
    failed = []
    for key, aliases in INDICES.items():
        st = status['indices'].get(key, {})
        live = next((n for n in names if norm(n) in {norm(a) for a in aliases}), None)
        tries = [n for n in [live, st.get('bse_name'), *aliases] if n]
        tries = list(dict.fromkeys(tries))
        have = load(key)
        before = len(have)
        backfill = full or not st.get('backfilled') or not have
        got, used = {}, None
        for name in tries:
            got = {}
            if backfill:
                a = START
                while a <= today:
                    b = min(dt.date(a.year, 12, 31), today)
                    part = fetch(name, a, b)
                    if part:
                        got.update(part)
                    a = b + dt.timedelta(days=1)
                    time.sleep(1.5)
            else:
                part = fetch(name, max(have) - dt.timedelta(days=20), today)
                got = part or {}
            if got:
                used = name
                break
            log(f'{key}: nothing under the name "{name}"')
        have.update(got)
        if have:
            save(key, have)
        st.update({
            'name': aliases[0], 'bse_name': used or st.get('bse_name'), 'rows': len(have),
            'first': min(have).isoformat() if have else None, 'last': max(have).isoformat() if have else None,
            'added': len(have) - before, 'updated': now.isoformat(timespec='minutes'),
            'error': None if got else 'BSE returned no data this run',
        })
        if backfill and got:
            st['backfilled'] = True
        big = jumps(have)
        st['big_moves'] = [f'{d} {p:+}%' for d, p in big[-5:]]
        status['indices'][key] = st
        log(f'{key}: {st["rows"]} days, {st["first"]} to {st["last"]}, {st["added"]} new' + (f', ERROR {st["error"]}' if st['error'] else ''))
        if not got:
            failed.append(key)
    status['updated'] = now.isoformat(timespec='minutes')
    status['log'] = LOG[-60:]
    DATA.mkdir(exist_ok=True)
    sp.write_text(json.dumps(status, indent=1) + '\n')
    # A run where BSE returned nothing at all fails, so GitHub emails the repo owner.
    if len(failed) == len(INDICES):
        sys.exit(1)


if __name__ == '__main__':
    main()
