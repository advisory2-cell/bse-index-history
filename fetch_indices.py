#!/usr/bin/env python3
"""Keep one CSV of daily closes per BSE index, from BSE's public index archive.

Uses the same request as BSE's own Historical Data page (www.bseindia.com/indices/indexarchivedata):
  https://api.bseindia.com/BseIndiaAPI/api/IndexArchDailyPAR/w?fmdt=DD/MM/YYYY&index=<CODE>&period=D&todt=DD/MM/YYYY

The first run (or --full) downloads everything from 1 Jan 2000 (or the index's first published day) in
one-year pieces. Later runs fetch the last 20 days again and merge them in, so a day missed by one run is
filled by the next.

Output: data/<KEY>.csv (date,close) and data/status.json (what each run got, what BSE replied, errors).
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
PAGE = 'https://www.bseindia.com/indices/indexarchivedata'
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
    'Accept': 'application/json, text/plain, */*',
    'Accept-Language': 'en-US,en;q=0.5',
    'Origin': 'https://www.bseindia.com',
    'Referer': PAGE,
    'Sec-Fetch-Site': 'same-site',
}
START = dt.date(2000, 1, 1)
DATA = Path(__file__).resolve().parent / 'data'
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
# File key -> (index name, BSE code from the "Select Index" list on BSE's Historical Data page)
INDICES = {
    'BSE500': ('BSE 500', 'BSE500'),
    'BSE100': ('BSE 100', 'BSE100'),
    'BSE150MIDCAP': ('BSE 150 MidCap Index', 'SPB15MIP'),
    'BSE250SMALLCAP': ('BSE 250 SmallCap Index', 'SPB25SIP'),
    'BSEFINSERV': ('BSE Financial Services', 'SPBSFIIP'),
}
# Request formats, newest first. The first one that returns closes for an index is remembered.
METHODS = ('IndexArchDailyPAR', 'IndexArchDaily', 'ProduceCSVForDate')
LOG = []
LAST = {}


def log(msg):
    print(msg, flush=True)
    LOG.append(msg)


session = requests.Session()
session.headers.update(HEADERS)


def get(url, params, tries=3):
    for i in range(tries):
        try:
            r = session.get(url, params=params, timeout=60)
            LAST.update(status=r.status_code, ctype=r.headers.get('content-type', '')[:40], size=len(r.content), head=r.text[:200].replace('\n', ' | '))
            if r.status_code == 200:
                return r
            log(f'  HTTP {r.status_code} for {r.url[:170]}')
        except requests.RequestException as e:
            LAST.update(status='error', ctype='', size=0, head=str(e)[:200])
            log(f'  network error: {e}')
        time.sleep(4 * (i + 1))
    return None


def dicts(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from dicts(v)
    elif isinstance(o, list):
        for v in o:
            yield from dicts(v)


DATE_FORMATS = ('%d/%m/%Y', '%d-%m-%Y', '%Y-%m-%d', '%d-%B-%Y', '%d-%b-%Y', '%d %b %Y', '%d %B %Y', '%d-%b-%y', '%d/%m/%y', '%b %d %Y')


def pdate(s):
    s = str(s).strip()
    m = re.match(r'/Date\((\d+)', s)
    if m:
        return dt.datetime.fromtimestamp(int(m.group(1)) / 1000, IST).date()
    m = re.match(r'(\d{4}-\d{2}-\d{2})[T ]', s)
    if m:
        s = m.group(1)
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


def close_key(keys):
    ks = [k for k in keys if 'close' in k.lower() and 'prev' not in k.lower()]
    exact = [k for k in ks if k.lower().replace('_', '').replace(' ', '') in ('close', 'iclose', 'closevalue', 'closeprice', 'closeindex')]
    return (exact or ks or [None])[0]


def date_key(keys):
    ks = [k for k in keys if 'date' in k.lower() and 'upd' not in k.lower()]
    return ks[0] if ks else None


def parse_json(payload):
    out = {}
    for d in dicts(payload):
        flat = [k for k in d if not isinstance(d[k], (dict, list))]
        dk, ck = date_key(flat), close_key(flat)
        if dk and ck:
            day, c = pdate(d[dk]), pnum(d[ck])
            if day and c and c > 0:
                out[day] = c
    return out


def parse_csv(text):
    rows = list(csv.reader(text.splitlines()))
    hi = next((i for i, r in enumerate(rows[:15]) if date_key(r) and close_key(r)), None)
    if hi is None:
        return {}
    head = rows[hi]
    di, ci = head.index(date_key(head)), head.index(close_key(head))
    out = {}
    for r in rows[hi + 1:]:
        if len(r) > max(di, ci):
            d, c = pdate(r[di]), pnum(r[ci])
            if d and c and c > 0:
                out[d] = c
    return out


def fetch(method, code, a, b, diag=None):
    if method == 'ProduceCSVForDate':
        params = {'strIndex': code, 'dtFromDate': a.strftime('%d/%m/%Y'), 'dtToDate': b.strftime('%d/%m/%Y'), 'period': 'D'}
    else:
        params = {'fmdt': a.strftime('%d/%m/%Y'), 'index': code, 'period': 'D', 'todt': b.strftime('%d/%m/%Y')}
    r = get(f'{API}/{method}/w', params)
    if diag is not None:
        diag.append(f'{method} {code} {a}..{b}: HTTP {LAST.get("status")} {LAST.get("ctype")} {LAST.get("size")} bytes: {LAST.get("head", "")[:150]}')
    if r is None:
        return None
    if method == 'ProduceCSVForDate':
        return parse_csv(r.text)
    try:
        return parse_json(r.json())
    except ValueError:
        return parse_csv(r.text)


def fetch_range(method, code, a, b, depth=0):
    """All closes from a to b, in one-year pieces; if BSE cuts a piece short, the missing part is asked for again."""
    out, x = {}, a
    while x <= b:
        y = min(x + dt.timedelta(days=365), b)
        part = fetch(method, code, x, y) or {}
        time.sleep(1.0)
        if part and depth < 6:
            lo, hi = min(part), max(part)
            if lo > x + dt.timedelta(days=12):
                part.update(fetch_range(method, code, x, lo - dt.timedelta(days=1), depth + 1))
            if hi < y - dt.timedelta(days=12):
                part.update(fetch_range(method, code, hi + dt.timedelta(days=1), y, depth + 1))
        out.update(part)
        x = y + dt.timedelta(days=1)
    return out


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
    now = dt.datetime.now(IST)
    today = now.date()
    sp = DATA / 'status.json'
    status = json.loads(sp.read_text()) if sp.exists() else {}
    status.setdefault('indices', {})
    status['diag'] = {}
    for key, (name, code) in INDICES.items():
        st = status['indices'].get(key, {})
        if st.get('method') not in METHODS:
            st['method'] = None
        have = load(key)
        before = len(have)
        backfill = full or not st.get('backfilled') or not have
        diag = status['diag'].setdefault(key, [])
        order = [st['method']] if st.get('method') else []
        order += [m for m in METHODS if m not in order]
        method, recent = None, {}
        for m in order:
            recent = fetch(m, code, today - dt.timedelta(days=20 if not backfill else 45), today, diag) or {}
            time.sleep(1.0)
            if recent:
                method = m
                break
        got = dict(recent)
        if method and backfill:
            log(f'{key}: {method} works; downloading history from {START}')
            got.update(fetch_range(method, code, START, today))
        have.update(got)
        if have:
            save(key, have)
        st.update({'name': name, 'code': code, 'method': method, 'rows': len(have), 'updated': now.isoformat(timespec='minutes'),
                   'first': min(have).isoformat() if have else None, 'last': max(have).isoformat() if have else None,
                   'added': len(have) - before, 'error': None if got else 'BSE returned no closes this run',
                   'big_moves': [f'{d} {p:+}%' for d, p in jumps(have)[-5:]]})
        if method and backfill and got:
            st['backfilled'] = True
        status['indices'][key] = st
        log(f'{key}: {st["rows"]} days, {st["first"]} to {st["last"]}, {st["added"]} new' + (f' ({st["error"]})' if st['error'] else ''))
    status['updated'] = now.isoformat(timespec='minutes')
    status['log'] = LOG[-80:]
    DATA.mkdir(exist_ok=True)
    sp.write_text(json.dumps(status, indent=1, default=str) + '\n')
    if all(not status['indices'][k].get('rows') for k in INDICES):
        sys.exit(1)


if __name__ == '__main__':
    main()
