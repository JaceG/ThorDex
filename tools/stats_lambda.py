"""ThorDex's usage report endpoint (an AWS Lambda behind a public function URL; set up by tools/stats_setup.sh).

The app (Stats.java) calls it at most once a day, only after the person said yes, with
?id=<random uuid>&v=<app version>&m=<device>&a=<Android API>&g=<guide:opens,...>&c=<last crash>.
Each device keeps one row a day in DynamoDB (a second report that day replaces it); rows expire after 400 days.
Nothing else is kept: not the caller's address, not headers.
"""
import datetime, os, re, time
from urllib.parse import parse_qs

import boto3

TABLE = boto3.resource('dynamodb').Table(os.environ.get('TABLE', 'thordex-stats'))
ID = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')
LIMITS = {'v': 20, 'm': 80, 'a': 3, 'g': 2000, 'c': 1500}  # longer values are cut, so a caller can't store much


def row(raw_query, now):
    """The row to store for a report, or None if it isn't one."""
    q = {k: v[0] for k, v in parse_qs(raw_query or '', keep_blank_values=True).items()}
    if not ID.match(q.get('id', '')):
        return None
    item = {'id': q['id'], 'day': datetime.datetime.fromtimestamp(now, datetime.timezone.utc).strftime('%Y-%m-%d'), 'ttl': int(now) + 400 * 86400}
    for k, n in LIMITS.items():
        if q.get(k):
            item[k] = q[k][:n]
    return item


def handler(event, context):
    item = row(event.get('rawQueryString'), time.time())
    if item is None:
        return {'statusCode': 400}
    TABLE.put_item(Item=item)
    return {'statusCode': 204}


if __name__ == '__main__':  # self-check: python3 tools/stats_lambda.py (needs boto3 installed, no AWS access)
    r = row('id=0f8fad5b-d9cb-469f-a165-70867728950e&v=1.2.2&m=AYN+Thor&a=33&g=unbound%3A2&c=' + 'x' * 5000, 0)
    assert r['m'] == 'AYN Thor' and r['g'] == 'unbound:2' and len(r['c']) == 1500 and r['day'] == '1970-01-01', r
    assert row('id=nope&v=1', 0) is None and row(None, 0) is None
    print('stats_lambda ok')
