#!/usr/bin/env python3

import json
import re
import subprocess
import time
from pathlib import Path
import requests
import yaml

LISTINGS_FILE = Path('listings.json')
README_FILE = Path('README.md')
COMPANIES_FILE = Path('companies.yml')

SKIP_DOMAINS = [
    'ibm.com',
    'tesla.com',
    'lockheedmartin.com',
]

REQUEST_DELAY = 0.75
REQUEST_TIMEOUT = 12


def load_workday_boards():
    if not COMPANIES_FILE.exists():
        return {}
    with open(COMPANIES_FILE) as f:
        data = yaml.safe_load(f)
    workday = data.get('workday', {})
    # Legacy dict form: {boards: {Company: tenant}}
    if isinstance(workday, dict) and 'boards' in workday:
        return {
            name: {'tenant': tenant, 'site': 'External', 'board_num': '1'}
            for name, tenant in (workday.get('boards') or {}).items()
        }
    # New list form: [{name, tenant, site, board_num}, ...]
    if isinstance(workday, list):
        out = {}
        for e in workday:
            if not isinstance(e, dict) or not e.get('tenant'):
                continue
            out[e['name']] = {
                'tenant': e['tenant'],
                'site': e.get('site') or 'External',
                'board_num': str(e.get('board_num', '1')),
            }
        return out
    return {}


def skip_domain(url):
    return any(d in url for d in SKIP_DOMAINS)


def check_url(url):
    if not url:
        return False
    if skip_domain(url):
        return True
    last_error = None
    for attempt in range(2):
        try:
            resp = requests.get(
                url,
                timeout=REQUEST_TIMEOUT,
                allow_redirects=True,
                headers={'User-Agent': 'Mozilla/5.0 (compatible; link-checker/1.0)'},
            )
            if resp.status_code >= 400:
                print(f'  HTTP {resp.status_code}: {url}')
            if resp.status_code in (403, 429) or resp.status_code >= 500:
                return None
            return resp.status_code < 400
        except (requests.Timeout, requests.ConnectionError) as error:
            last_error = error
            if attempt == 0:
                time.sleep(1)
                continue
            print(f'  timeout or connection error: {url}: {error}')
            return None
        except requests.TooManyRedirects:
            print(f'  too many redirects: {url}')
            return False
        except Exception as error:
            print(f'  could not check {url!r}: {error}')
            return None
    return None if last_error else False


def try_workday_fix(url, workday_boards, company_name):
    if 'myworkdayjobs.com' not in url and 'workday.com' not in url:
        return None
    info = workday_boards.get(company_name)
    if not info:
        return None
    if isinstance(info, str):
        tenant, site, board_num = info, 'External', '1'
    else:
        tenant = info.get('tenant') or ''
        site = info.get('site') or 'External'
        board_num = str(info.get('board_num') or '1')
    if not tenant:
        return None
    # Keep the full Workday job path (location + posting slug). Capturing only
    # the first segment collapses distinct jobs onto the same location page.
    match = re.search(r'/(?:apply|job)/(.+?)(?:\?|$)', url)
    if not match:
        return None
    job_path = match.group(1).rstrip('/')
    if not job_path or '/' not in job_path:
        return None

    candidates = [
        f'https://{tenant}.wd{board_num}.myworkdayjobs.com/{site}/job/{job_path}',
        f'https://{tenant}.wd{board_num}.myworkdayjobs.com/en-US/{site}/job/{job_path}',
        f'https://{tenant}.wd{board_num}.myworkdayjobs.com/job/{job_path}',
    ]
    host_match = re.match(
        r'(https://[^/]+\.wd\d+\.myworkdayjobs\.com)(?:/en-US)?(/[^/]+)?/job/',
        url,
    )
    if host_match:
        host = host_match.group(1)
        existing_site = (host_match.group(2) or '').lstrip('/')
        if existing_site:
            candidates.insert(0, f'{host}/{existing_site}/job/{job_path}')
        candidates.insert(0, f'{host}/job/{job_path}')

    seen = set()
    for fixed in candidates:
        if fixed in seen:
            continue
        seen.add(fixed)
        if fixed.rstrip('/') == url.split('?')[0].rstrip('/'):
            continue
        if check_url(fixed):
            return fixed
    return None


def url_key(url):
    return url.split('?', 1)[0].lower().rstrip('/')


def main():
    with open(LISTINGS_FILE) as f:
        listings = json.load(f)

    workday_boards = load_workday_boards()
    used_urls = {
        url_key(e.get('url', ''))
        for e in listings
        if e.get('url', '').strip()
    }

    changed = False
    checked = 0
    broken = 0
    skipped = 0
    for entry in listings:
        url = entry.get('url', '').strip()
        if not url:
            continue

        checked += 1
        is_live = check_url(url)
        time.sleep(REQUEST_DELAY)

        if is_live is None:
            skipped += 1
            print(f'Skipping uncertain link: {entry["company"]} — {entry["role"]}')
            continue

        if not is_live:
            broken += 1
            fixed = try_workday_fix(url, workday_boards, entry.get('company', ''))
            if fixed:
                fixed_key = url_key(fixed)
                old_key = url_key(url)
                if fixed_key != old_key and fixed_key in used_urls:
                    # Same posting already listed under the canonical Workday URL.
                    print(
                        f'Dropping duplicate after Workday fix: '
                        f'{entry["company"]} — {entry["role"]}'
                    )
                    used_urls.discard(old_key)
                    entry['url'] = ''
                    changed = True
                else:
                    print(f'Fixed Workday URL for {entry["company"]}: {fixed}')
                    used_urls.discard(old_key)
                    used_urls.add(fixed_key)
                    entry['url'] = fixed
                    changed = True
                    time.sleep(REQUEST_DELAY)
            else:
                print(f'Marking closed: {entry["company"]} — {entry["role"]}')
                used_urls.discard(url_key(url))
                entry['url'] = ''
                changed = True

    if changed:
        with open(LISTINGS_FILE, 'w') as f:
            json.dump(listings, f, indent=2)
            f.write('\n')
        subprocess.run(['python3', '.github/scripts/rebuild_readme.py'], check=True)
        print('Updated listings and README.')
    else:
        print('All links are live, no changes needed.')
    print(f'Checked {checked} URLs, {broken} broken, {skipped} left unchanged after timeout or temporary errors.')


if __name__ == '__main__':
    main()
