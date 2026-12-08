#!/usr/bin/env python3
"""Prints what the opt-in usage reports say: tools/stats.py [DAYS]   (default 30; needs the AWS CLI signed in)

Reads the thordex-stats table that tools/stats_lambda.py writes (one row per device per day): devices, their app
versions, devices and Android versions, guides opened, and crashes. Only people who said yes are counted.
"""
import collections, datetime, json, os, subprocess, sys


def rows():
    out = subprocess.run(['aws', 'dynamodb', 'scan', '--table-name', 'thordex-stats', '--output', 'json'],
                         env={**os.environ, 'AWS_REGION': os.environ.get('AWS_REGION', 'us-east-1'), 'AWS_PAGER': ''},
                         check=True, capture_output=True, text=True).stdout
    for item in json.loads(out)['Items']:  # the CLI follows every page of the scan itself
        yield {k: v.get('S', v.get('N')) for k, v in item.items()}


def report(items, today, span):
    since = (today - datetime.timedelta(days=span - 1)).isoformat()
    week = (today - datetime.timedelta(days=6)).isoformat()
    items = [r for r in items if r['day'] >= since]
    latest, days = {}, collections.defaultdict(set)
    opens, guide_devices, crashes = collections.Counter(), collections.defaultdict(set), collections.Counter()
    example = {}
    for r in items:
        days[r['day']].add(r['id'])
        if r['id'] not in latest or latest[r['id']]['day'] <= r['day']:
            latest[r['id']] = r
        for c in filter(None, r.get('g', '').split(',')):
            guide, _, n = c.rpartition(':')
            opens[guide] += int(n) if n.isdigit() else 1
            guide_devices[guide].add(r['id'])
        if r.get('c'):
            first = r['c'].split('\n')[0]
            crashes[first] += 1
            example.setdefault(first, r['c'])
    lines = [f'Usage reports since {since} (only people who said yes)',
             f'  devices: {len(latest)} in {span} days, {len(set().union(*[s for d, s in days.items() if d >= week]))} in the last 7, '
             f'{len(days.get(today.isoformat(), ()))} today']
    for title, key in (('app version', 'v'), ('device', 'm'), ('Android API', 'a')):
        lines.append(f'  by {title}: ' + ', '.join(f'{k} {n}' for k, n in collections.Counter(r.get(key, '?') for r in latest.values()).most_common()))
    lines.append('\nGuides opened (opens, devices)')
    lines += [f'  {g}: {n}, {len(guide_devices[g])}' for g, n in opens.most_common()]
    lines.append('\nCrashes')
    lines += [f'  {n} x {c}\n    ' + example[c].strip().replace('\n', '\n    ') for c, n in crashes.most_common()]
    return '\n'.join(lines)


if __name__ == '__main__':
    if sys.argv[1:2] == ['--check']:
        t = datetime.date(2026, 12, 8)
        out = report([{'id': 'a', 'day': '2026-12-08', 'v': '1.2.2', 'm': 'AYN Thor', 'a': '33', 'g': 'unbound:2,pokemmo:1'},
                      {'id': 'a', 'day': '2026-12-01', 'v': '1.2.1', 'g': 'unbound:1', 'c': 'java.lang.X: boom\nat Y'},
                      {'id': 'b', 'day': '2026-10-01', 'v': '1.0.0'}], t, 30)
        assert 'devices: 1 in 30 days, 1 in the last 7, 1 today' in out and 'unbound: 3, 1' in out and 'app version: 1.2.2 1' in out and '1 x java.lang.X: boom' in out, out
        print('stats ok')
    else:
        print(report(list(rows()), datetime.date.today(), int(sys.argv[1]) if len(sys.argv) > 1 else 30))
