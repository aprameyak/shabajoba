#!/usr/bin/env python3

import json
import os
import re
import sys
import time
import datetime
import subprocess
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_listings import validate_duplicate_urls, validate_entry

LISTINGS_FILE = Path('listings.json')
SEEN_FILE = Path('.github/data/seen_jobs.json')
CLASSIFICATIONS_FILE = Path('.github/data/title_classifications.json')
LOCATION_CACHE_FILE = Path('.github/data/location_normalizations.json')
GEMINI_USAGE_FILE = Path('.github/data/gemini_usage.json')

CLAUDE_MODEL = os.environ.get('GROQ_MODEL', 'openai/gpt-oss-20b')
LLM_API_URL = os.environ.get(
    'LLM_API_URL', 'https://api.groq.com/openai/v1/chat/completions'
)

EE_TITLE_KEYWORDS = [
    'electrical engineer', 'electrical engineering', 'electrical',
    'electronics engineer', 'electronics', 'interconnect',
    'hardware engineer', 'hardware engineering', 'hardware intern',
    'hardware r&d', 'hardware design', 'hardware development',
    'hardware systems', 'hardware developer', 'hardware quality',
    'hardware embedded',     'analog engineer', 'analog design', 'analog validation', 'analog ',
    'digital design', 'digital circuit',
    'rf engineer', 'rf design', 'rf cyber', 'rf technology', 'wireless',
    'power engineer', 'power design', 'signal integrity',
    'pcb design', 'pcb engineer', 'vlsi', 'asic', 'fpga', 'embedded hardware',
    'test engineer', 'test engineering', 'test solutions', 'signal processing',
    'circuit design', 'circuitry', 'circuit analysis', 'circuits',
    'soi design', 'soi ',
    'photonics', 'photonic', 'mixed signal', 'mixed-signal', 'power electronics',
    'silicon', 'semiconductor', 'ic design', 'chip design', 'chip simulation',
    'soc design', 'soc engineer', 'verification engineer', 'physical design',
    'layout engineer', 'layout design', 'field applications engineer',
    'hardware applications', 'power systems', 'electric vehicle',
    'battery systems', 'battery engineer', 'motor control', 'avionics',
    'electrical systems', 'microelectronics', 'optoelectronics', 'electro-optical',
    'radar', 'antenna', 'electromagnetics', 'high voltage', 'power conversion',
    'inverter', 'substation', 'relay protection', 'protection engineer',
    'silicon photonics', 'test development engineer',
    'hardware validation', 'hardware verification', 'chip validation',
    'characterization engineer', 'device characterization', 'device engineer',
    'dft ', 'design for test', 'electrical intern', 'analog intern', 'rf intern',
    'fpga intern', 'asic intern', 'vlsi intern', 'pcb intern',
    'rfid', 'electro-mechanical', 'electromechanical', 'power engineering',
    'grid engineering', 'transmission engineer', 'distribution engineer',
    'dram', 'sram', 'nand', 'flash design', 'computer architecture',
    'hardware technolog', 'mems', 'lithography', 'photomask',
    'process integration', 'wafer', 'chiplet', 'serdes', 'phy design',
    'design verification', 'dsp/', 'dsp engineer', 'optical',
    'show control hardware', 'hardware undergrad', 'hardware masters',
    'automated test', 'product test', 'board design', 'schematic',
    'hardware reliability', 'hardware test', 'electrical platform',
    'platform hardware', 'firmware/hardware', 'hardware/firmware',
    'integration and test', 'audio test', 'instrumentation', 'i&c',
    'high performance analog', 'electronics hardware', 'electronics design',
    'vehicle electronics', 'subsystem test', 'computer-aided design',
    'cad engineer',
]


EXCLUDE_TITLE_KEYWORDS = [
    'software engineer', 'software developer', 'data scientist',
    'machine learning engineer', 'ml engineer', 'data engineer',
    'backend engineer', 'frontend engineer', 'full stack', 'fullstack',
    'devops', 'site reliability', 'sre', 'marketing', 'sales', 'hr',
    'recruiter', 'finance', 'accounting', 'legal', 'mechanical engineer',
    'civil engineer', 'chemical engineer', 'product manager',
    'program manager', 'business analyst', 'supply chain', 'counsel',
    'industrial engineer', 'manufacturing engineer', 'operations analyst',
    'entry level', 'entry-level', 'new grad', 'new graduate', 'full-time',
    'full time', 'process engineer', 'manufacturing process',
    'quality engineer', 'facilities', 'human resources',
    'software test', 'software quality', 'qa engineer', 'sdet',
    'servicenow', 'salesforce', 'product analyst', 'business intern',
    'embedded software', 'software development', 'gen-ai', 'gen ai',
    'machine learning software', 'ml software', 'ai software',
    'structural engineer', 'civil engineer', 'architect intern',
    'asset management', 'business intelligence', 'firmware engineer',
    'project engineer', 'grid data', 'digital grid management',
    'mechanical design', 'structures intern', 'mba', 'cnc ',
    'market access', 'systems administrator', 'ehs', 'pricing',
    'propulsion', 'structural dynamics', 'flight loads',
    'lab technician', 'test technician', 'optics r&d technician',
    'reliability and statistics', 'technician intern',
]


INTERNSHIP_KEYWORDS = [
    'co-op', 'coop', 'co op',
    'student', 'pathways', 'coöop',
]

US_CA_LOCATION_TOKENS = {
    'al', 'ak', 'az', 'ar', 'ca', 'co', 'ct', 'de', 'fl', 'ga',
    'hi', 'id', 'il', 'in', 'ia', 'ks', 'ky', 'la', 'me', 'md',
    'ma', 'mi', 'mn', 'ms', 'mo', 'mt', 'ne', 'nv', 'nh', 'nj',
    'nm', 'ny', 'nc', 'nd', 'oh', 'ok', 'or', 'pa', 'ri', 'sc',
    'sd', 'tn', 'tx', 'ut', 'vt', 'va', 'wa', 'wv', 'wi', 'wy', 'dc',
    'ab', 'bc', 'mb', 'nb', 'nl', 'ns', 'nt', 'nu', 'on', 'pe', 'qc', 'sk', 'yt',
}

US_CA_LOCATION_PHRASES = [
    'remote', 'united states', 'canada', 'u.s.', 'usa', 'u.s.a',
]

GEMINI_DAILY_LIMIT = 1400
GEMINI_DELAY = 4.2


def load_gemini_usage():
    if GEMINI_USAGE_FILE.exists():
        with open(GEMINI_USAGE_FILE) as f:
            data = json.load(f)
        today = datetime.date.today().isoformat()
        if data.get('date') != today:
            return {'date': today, 'count': 0}
        return data
    return {'date': datetime.date.today().isoformat(), 'count': 0}


def save_gemini_usage(usage):
    with open(GEMINI_USAGE_FILE, 'w') as f:
        json.dump(usage, f)


def load_json(path, default):
    if path.exists():
        with open(path) as f:
            return json.load(f)
    return default


def save_json(path, data):
    with open(path, 'w') as f:
        json.dump(data, f, indent=2)
        f.write('\n')


def normalize_url(url):
    url = url.strip().split('?')[0].lower()
    url = re.sub(r'[?&](utm_\w+|source|ref|gh_src)=[^&]*', '', url)
    return url.rstrip('/')


BLOCKED_APPLY_HOSTS = {
    'simplify.jobs',
    'www.simplify.jobs',
    'zapply.jobs',
    'www.zapply.jobs',
    'dreamworkhq.com',
    'www.dreamworkhq.com',
    'intern-list.com',
    'www.intern-list.com',
}

REDIRECT_APPLY_HOSTS = {
    'go.vansh.nyc',
}


def apply_url_host(url):
    try:
        return urlparse(url).netloc.lower()
    except Exception:
        return ''


def is_jobright_url(url):
    host = apply_url_host(url)
    return host in ('jobright.ai', 'www.jobright.ai') or host.endswith('.jobright.ai')


def is_affiliate_apply_url(url):
    host = apply_url_host(url)
    if not host:
        return False
    if host in BLOCKED_APPLY_HOSTS or host in REDIRECT_APPLY_HOSTS:
        return True
    return is_jobright_url(url)


def sanitize_apply_url(url, allow_jobright=False):
    if not url:
        return ''
    url = url.strip()
    if is_jobright_url(url):
        return url if allow_jobright else ''
    if apply_url_host(url) in BLOCKED_APPLY_HOSTS:
        return ''
    parsed = urlparse(url)
    path = parsed.path or ''
    if path.rstrip('/').endswith('/login'):
        path = re.sub(r'/login/?$', '/job', path)
        url = parsed._replace(path=path, query='', fragment='').geturl()
    return url


def unwrap_apply_url(url, timeout=15, allow_jobright=False):
    if not url:
        return ''
    url = url.strip()
    host = apply_url_host(url)
    if not host:
        return ''
    if is_jobright_url(url):
        return url if allow_jobright else ''
    if host in BLOCKED_APPLY_HOSTS:
        return ''
    if host not in REDIRECT_APPLY_HOSTS:
        return sanitize_apply_url(url, allow_jobright=allow_jobright)
    try:
        resp = requests.get(
            url,
            timeout=timeout,
            allow_redirects=True,
            headers={'User-Agent': 'Mozilla/5.0 (compatible; Shabajoba/1.0)'},
        )
        final = (resp.url or '').strip()
    except Exception:
        return ''
    return sanitize_apply_url(final, allow_jobright=allow_jobright)


COMPANY_ALIASES = {
    'Anduril Industries': 'Anduril',
    'Axcelis Technologies': 'Axcelis',
    'Booz Allen': 'Booz Allen Hamilton',
    'Cadence': 'Cadence Design Systems',
    'Danaher': 'Danaher Corporation',
    'Emerson': 'Emerson Electric',
    'Figure': 'Figure AI',
    'GE Healthcare': 'GE HealthCare',
    'GE Appliances, a Haier company': 'GE Appliances',
    'General Dynamics Mission Systems, Inc.': 'General Dynamics Mission Systems',
    'HP Inc': 'HP',
    'IMC': 'IMC Trading',
    'K2 Space Corporation': 'K2 Space',
    'Marvell': 'Marvell Technology',
    'Moog Inc.': 'Moog',
    'Motorola': 'Motorola Solutions',
    'Rocket Lab USA': 'Rocket Lab',
    'Sensata': 'Sensata Technologies',
    'Stanley Black and Decker': 'Stanley Black & Decker',
    'Stryten': 'Stryten Energy',
    'Techtronic Industries - TTI': 'Techtronic Industries (TTI)',
    'Varda Space Industries': 'Varda Space',
    'WSP in the U.S.': 'WSP',
    'Akuna Capital University': 'Akuna Capital',
}

US_STATE_NAMES = {
    'alabama': 'AL', 'alaska': 'AK', 'arizona': 'AZ', 'arkansas': 'AR',
    'california': 'CA', 'colorado': 'CO', 'connecticut': 'CT', 'delaware': 'DE',
    'florida': 'FL', 'georgia': 'GA', 'hawaii': 'HI', 'idaho': 'ID',
    'illinois': 'IL', 'indiana': 'IN', 'iowa': 'IA', 'kansas': 'KS',
    'kentucky': 'KY', 'louisiana': 'LA', 'maine': 'ME', 'maryland': 'MD',
    'massachusetts': 'MA', 'michigan': 'MI', 'minnesota': 'MN', 'mississippi': 'MS',
    'missouri': 'MO', 'montana': 'MT', 'nebraska': 'NE', 'nevada': 'NV',
    'new hampshire': 'NH', 'new jersey': 'NJ', 'new mexico': 'NM', 'new york': 'NY',
    'north carolina': 'NC', 'north dakota': 'ND', 'ohio': 'OH', 'oklahoma': 'OK',
    'oregon': 'OR', 'pennsylvania': 'PA', 'rhode island': 'RI', 'south carolina': 'SC',
    'south dakota': 'SD', 'tennessee': 'TN', 'texas': 'TX', 'utah': 'UT',
    'vermont': 'VT', 'virginia': 'VA', 'washington': 'WA', 'west virginia': 'WV',
    'wisconsin': 'WI', 'wyoming': 'WY', 'district of columbia': 'DC',
}

CA_PROVINCE_NAMES = {
    'ontario': 'ON', 'quebec': 'QC', 'british columbia': 'BC', 'alberta': 'AB',
    'manitoba': 'MB', 'saskatchewan': 'SK', 'nova scotia': 'NS',
    'new brunswick': 'NB', 'newfoundland': 'NL', 'newfoundland and labrador': 'NL',
    'prince edward island': 'PE', 'northwest territories': 'NT', 'nunavut': 'NU',
    'yukon': 'YT',
}

# Major CA cities when ATS gives `Canada, City` with no province.
CA_CITY_PROVINCES = {
    'toronto': 'ON', 'ottawa': 'ON', 'mississauga': 'ON', 'hamilton': 'ON',
    'london': 'ON', 'kitchener': 'ON', 'waterloo': 'ON', 'markham': 'ON',
    'montreal': 'QC', 'quebec': 'QC', 'quebec city': 'QC',
    'vancouver': 'BC', 'victoria': 'BC', 'burnaby': 'BC', 'richmond': 'BC',
    'calgary': 'AB', 'edmonton': 'AB',
    'winnipeg': 'MB', 'saskatoon': 'SK', 'regina': 'SK',
    'halifax': 'NS',
}


def unmash_locations(loc):
    """Fix mashed multi-city strings like `City, STCity, ST` → `City, ST; City, ST`."""
    if not loc:
        return loc
    parts = []
    for seg in str(loc).split(';'):
        seg = seg.strip()
        if not seg:
            continue
        fixed = re.sub(r'(,\s*[A-Z]{2})(?=[A-Z])', r'\1; ', seg)
        parts.extend(p.strip() for p in fixed.split(';') if p.strip())
    return '; '.join(parts)


def _ca_region_abbr(token):
    token = token.strip()
    if len(token) == 2 and token.lower() in US_CA_LOCATION_TOKENS:
        return token.upper()
    return CA_PROVINCE_NAMES.get(token.lower())


def normalize_location_segment(loc):
    """Normalize one ATS location segment to `City, ST` / `Remote (US|Canada)`."""
    return _tidy_location_segment(_normalize_location_segment(loc))


def _tidy_location_segment(loc):
    """Final consistency pass: `City, ST` spacing, `Fort` spelling, state-level remote."""
    if not loc:
        return loc
    loc = re.sub(r'\s*,\s*(?=[A-Z]{2}$)', ', ', loc.strip())
    m = re.match(r'^remote,\s*([A-Z]{2})$', loc, re.I)
    if m:
        return 'Remote (Canada)' if m.group(1).upper() in CA_PROVINCE_NAMES.values() else 'Remote (US)'
    return re.sub(r'^Ft\.?\s+', 'Fort ', loc)


def _normalize_location_segment(loc):
    if not loc:
        return loc
    loc = loc.strip()
    # Drop pure country-only
    if loc.lower() in ('united states', 'usa', 'us', 'u.s.', 'u.s.a.'):
        return 'Remote (US)'
    if loc.lower() in ('canada',):
        return 'Remote (Canada)'

    # Country-first commas: US, CA, Santa Clara / United States, CA, Santa Clara
    m = re.match(
        r'^(?:US|USA|U\.S\.A?\.?|United States),\s*([A-Z]{2}),\s*(.+)$',
        loc, re.I,
    )
    if m and m.group(1).lower() in US_CA_LOCATION_TOKENS:
        city = m.group(2).strip().strip(' ,')
        return f'{city}, {m.group(1).upper()}'

    # Canada, ON, Toronto / Canada, Ontario, Toronto
    m = re.match(r'^Canada,\s*([^,]+),\s*(.+)$', loc, re.I)
    if m:
        abbr = _ca_region_abbr(m.group(1))
        if abbr:
            return f'{m.group(2).strip().strip(" ,")}, {abbr}'

    # Canada, Toronto (city only — no province)
    m = re.match(r'^Canada,\s*(.+)$', loc, re.I)
    if m:
        city = m.group(1).strip().strip(' ,')
        abbr = CA_CITY_PROVINCES.get(city.lower())
        if abbr:
            return f'{city}, {abbr}'

    # Workday-style: US-MD-Baltimore / US-CA-EL SEGUNDO-R01 ~ ... / CA-QC-LONGUEUIL-J01
    m = re.match(r'^(?:US|CA)-([A-Z]{2})-([A-Za-z0-9 .\'-]+)', loc)
    if m and m.group(1).lower() in US_CA_LOCATION_TOKENS:
        city = re.split(r'\s*~\s*', m.group(2))[0].strip(' -')
        if '--' in city:
            city = re.split(r'-{2,}', city)[0].replace('-', ' ')
        city = re.sub(r'-[A-Za-z]{0,3}\d+.*$', '', city).strip(' -')
        city = city.title() if city.isupper() or city.islower() else city
        city = re.sub(r'\bMc([a-z])', lambda c: 'Mc' + c.group(1).upper(), city)
        return f'{city}, {m.group(1).upper()}'

    # United States-Maryland-Baltimore / Canada-Ontario-Toronto
    m = re.match(r'^United States-([A-Za-z ]+)-(.+)$', loc, re.I)
    if m:
        abbr = US_STATE_NAMES.get(m.group(1).strip().lower())
        if abbr:
            return f'{m.group(2).strip()}, {abbr}'
    m = re.match(r'^Canada-([A-Za-z ]+)-(.+)$', loc, re.I)
    if m:
        abbr = CA_PROVINCE_NAMES.get(m.group(1).strip().lower())
        if abbr:
            return f'{m.group(2).strip()}, {abbr}'

    # Strip trailing country / zip
    loc = re.sub(r',?\s*United States( of America)?\s*$', '', loc, flags=re.I)
    loc = re.sub(r',?\s*USA\s*$', '', loc, flags=re.I)
    loc = re.sub(r',\s*US\s*$', '', loc)
    loc = re.sub(r',?\s*Canada\s*$', '', loc, flags=re.I)
    loc = re.sub(r',\s*\d{5}(-\d{4})?\s*$', '', loc)
    loc = loc.strip(' ,')

    # City, FullState -> City, ST
    for name, abbr in {**US_STATE_NAMES, **CA_PROVINCE_NAMES}.items():
        m = re.match(rf'^(.+),\s*{re.escape(name)}\s*$', loc, re.I)
        if m:
            return f'{m.group(1).strip()}, {abbr}'

    # "Salem VA USA" / "City ST"
    m = re.match(r'^([A-Za-z .\'-]+?)\s+([A-Z]{2})\s*(USA)?$', loc)
    if m and m.group(2).lower() in US_CA_LOCATION_TOKENS:
        return f'{m.group(1).strip()}, {m.group(2).upper()}'

    # "MI - Detroit Sales Office"
    m = re.match(r'^([A-Z]{2})\s*[-–]\s*([A-Za-z .]+)', loc)
    if m and m.group(1).lower() in US_CA_LOCATION_TOKENS:
        city = re.sub(r'\s+(Sales Office|Office|Site|Campus).*$', '', m.group(2), flags=re.I)
        return f'{city.strip()}, {m.group(1).upper()}'

    # Tewksbury-Tb1, MA / Tucson-M02, AZ — drop building codes
    m = re.match(r'^(.+?)-[A-Za-z]{0,3}\d+,\s*([A-Z]{2})$', loc)
    if m:
        return f'{m.group(1).strip()}, {m.group(2)}'

    # Existing City, ST — strip campus suffixes
    m = re.match(r'^(.+,\s*[A-Z]{2})\s*[-–\u2013].+$', loc)
    if m:
        return m.group(1).strip()

    return loc


def normalize_location(loc):
    """Normalize ATS locations to `City, ST` / `Remote (US|Canada)`."""
    loc = unmash_locations(loc)
    if not loc:
        return loc
    segments = []
    for p in loc.split(';'):
        p = p.strip()
        # "St. Petersburg/Tampa, FL" -> two locations in the same state
        m = re.match(r'^([^,/]+(?:/[^,/]+)+),\s*([A-Z]{2})$', p)
        if m:
            segments += [f'{city.strip()}, {m.group(2)}' for city in m.group(1).split('/')]
        elif p:
            segments.append(p)
    parts = list(dict.fromkeys(normalize_location_segment(p) for p in segments))
    return '; '.join(parts)


_LOCATION_SEGMENT_OK = re.compile(r',\s*[A-Z]{2}$|Remote\s*\(', re.I)
_COUNTRY_IN_LOCATION = re.compile(r'United States|Canada(?!\))', re.I)


def location_passes_validation(loc):
    """Match validate_listings.py rules so we never commit a format that fails CI."""
    if not loc or not str(loc).strip():
        return False
    if _COUNTRY_IN_LOCATION.search(loc):
        return False
    for seg in str(loc).split(';'):
        seg = seg.strip()
        if not seg:
            continue
        if not _LOCATION_SEGMENT_OK.search(seg):
            return False
    return True


def parse_claude_json(raw):
    """Parse Claude text that may include markdown fences or leading prose."""
    text = (raw or '').strip()
    if not text:
        raise ValueError('empty Claude response')
    fence = re.search(r'```(?:json)?\s*([\s\S]*?)```', text, re.I)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = min(
            (i for i in (text.find('['), text.find('{')) if i >= 0),
            default=-1,
        )
        if start < 0:
            raise
        return json.loads(text[start:])


def _claude_message(api_key, prompt, max_tokens):
    key = (
        api_key
        or os.environ.get('GROQ_API_KEY')
        or os.environ.get('ANTHROPIC_API_KEY')
        or ''
    ).strip()
    if not key:
        raise ValueError('missing LLM API key')
    tokens = max(int(max_tokens or 0), 800)
    resp = requests.post(
        LLM_API_URL,
        headers={
            'Authorization': f'Bearer {key}',
            'Content-Type': 'application/json',
            'User-Agent': 'shabajoba/1.0',
        },
        json={
            'model': CLAUDE_MODEL,
            'temperature': 0,
            'max_tokens': tokens,
            'messages': [
                {
                    'role': 'system',
                    'content': 'Respond with JSON only. No markdown fences.',
                },
                {'role': 'user', 'content': prompt},
            ],
        },
        timeout=120,
    )
    resp.raise_for_status()
    msg = resp.json()['choices'][0]['message']
    text = (msg.get('content') or '').strip()
    if not text:
        raise ValueError('empty LLM response')
    return text


def batch_normalize_locations_claude(raw_locations, api_key, cache):
    """
    Cheap Haiku fallback for ATS location strings regex couldn't normalize.
    One tiny batched call per scrape; results cached forever by raw string.
    """
    if not api_key:
        return {}
    pending = []
    seen = set()
    for raw in raw_locations:
        key = (raw or '').strip()
        if not key or key in seen:
            continue
        seen.add(key)
        cached = cache.get(key)
        if cached and location_passes_validation(cached):
            continue
        if cached == '':
            continue  # previously marked unfixable
        pending.append(key)
    if not pending:
        return {k: cache[k] for k in seen if cache.get(k)}

    numbered = '\n'.join(f'{i + 1}. {loc}' for i, loc in enumerate(pending))
    prompt = (
        'US/CA only → City, ST or Remote (US|Canada); multi="; "; else "". '
        'JSON string array, same order.\n'
        f'{numbered}'
    )
    try:
        raw = _claude_message(
            api_key, prompt, max_tokens=min(512, 32 + 24 * len(pending)),
        )
        parsed = parse_claude_json(raw)
        if not isinstance(parsed, list):
            raise ValueError(f'expected JSON array, got {type(parsed).__name__}')
        for i, key in enumerate(pending):
            if i >= len(parsed):
                break
            fixed = str(parsed[i] or '').strip()
            if fixed and location_passes_validation(fixed):
                cache[key] = fixed
            elif fixed == '':
                cache[key] = ''  # model said non-US/CA; do not retry
            # incomplete/invalid answers: leave uncached so a later run can retry
        print(f'Claude location normalize: fixed {sum(1 for k in pending if cache.get(k))}/{len(pending)}')
    except Exception as e:
        print(f'Claude location normalize error: {e}')
    return {k: cache[k] for k in seen if cache.get(k)}


def resolve_location(raw_loc, cache=None):
    """Regex normalize first; use Haiku cache hits when regex still fails."""
    location = normalize_location(raw_loc)
    if location_passes_validation(location):
        return location
    if cache is not None:
        cached = cache.get((raw_loc or '').strip())
        if cached and location_passes_validation(cached):
            return cached
    return None


def is_us_or_canada(location_text):
    if not location_text:
        return False
    loc = location_text.lower().strip()
    for phrase in US_CA_LOCATION_PHRASES:
        if phrase in loc:
            return True
    foreign_phrases = (
        'united kingdom', 'germany', 'france', 'india', 'china',
        'singapore', 'japan', 'south korea', 'taiwan', 'israel', 'australia',
        'netherlands', 'ireland', 'switzerland', 'sweden', 'mexico', 'brazil',
        'hong kong', 'united arab emirates', 'dubai', 'remote - europe', 'emea',
    )
    if any(f in loc for f in foreign_phrases):
        if not any(p in loc for p in ('united states', 'canada', 'u.s.', 'usa')):
            tokens = re.findall(r'\b([a-z]{2})\b', loc)
            if not any(t in US_CA_LOCATION_TOKENS for t in tokens):
                return False
    tokens = re.findall(r'\b([a-z]{2})\b', loc)
    return any(t in US_CA_LOCATION_TOKENS for t in tokens)


def is_ee_title(title):
    t = title.lower()
    if any(kw in t for kw in EXCLUDE_TITLE_KEYWORDS):
        return False
    # EE-only list: any software-titled role is out (avionics software, etc.)
    if 'software' in t:
        return False
    # Bare "systems engineer" is too ambiguous (often IT/SWE) — require EE signals
    if 'systems engineer' in t or 'systems engineering' in t:
        if not any(x in t for x in (
            'electrical', 'avionics', 'hardware', 'power', 'rf', 'embedded',
            'radar', 'antenna', 'fpga', 'asic', 'analog', 'digital',
        )):
            return False
    return any(kw in t for kw in EE_TITLE_KEYWORDS)


HARDWARE_CATEGORY_REJECT = re.compile(
    r'thermal|mechanical|packag|manufactur|technician|specialist|supply|facilit|'
    r'sales|marketing|finance|legal|logistic|\bhr\b|recruit|data scientist|'
    r'machine learning|\bml\b|cloud|\bai\b|research scientist|quant|'
    r'product manager|program manager|\bqa\b|mba|process engineer|structur|civil|'
    r'chemical|electrochem|propulsion|aerodynam|software|\bswe\b|firmware|'
    r'full[- ]?stack|backend|frontend|devops|robotic|systems engineer|'
    r'systems engineering|system architecture|system technology|lab operations|'
    r'telematics|access control',
    re.I,
)

GENERIC_TITLE_WORDS = re.compile(
    r'\b(intern(?:ship)?s?|co-?ops?|engineer(?:ing)?|undergrad(?:uate)?|graduate|'
    r'summer|spring|fall|winter|20\d\d|multiple|teams?|bs|ms|phd|student|year|'
    r'round|and|or|the|of|for|program)\b|[^a-z]+',
    re.I,
)


def is_ee_hardware_category_title(title):
    if is_ee_title(title):
        return True
    t = title.lower()
    if any(kw in t for kw in EXCLUDE_TITLE_KEYWORDS):
        return False
    if HARDWARE_CATEGORY_REJECT.search(title):
        return False
    return bool(GENERIC_TITLE_WORDS.sub('', title).strip())


def is_internship(title):
    t = title.lower()
    if re.search(r'\bintern(?:ship)?s?(?![a-z])', t) or any(kw in t for kw in INTERNSHIP_KEYWORDS):
        return True
    if any(x in t for x in ('entry level', 'entry-level', 'new grad', 'new graduate')):
        return False
    return False


def infer_education(title):
    t = title.lower()
    if 'phd' in t or 'doctoral' in t or 'doctorate' in t:
        return 'PhD'
    if 'master' in t or ' ms ' in t or 'graduate student' in t:
        return 'Masters'
    if re.search(r'\bgrad(uate)? intern', t):
        return 'Masters; PhD'
    if 'bs/ms' in t:
        return 'Undergrad; Masters'
    return 'Undergrad'


def sanitize_listing_role(company, role):
    """Normalize scraped titles so validate_listings.py passes."""
    role = re.sub(r',?\s*(Onsite|On-site|Remote|Hybrid)\s*$', '', role, flags=re.I)
    role = re.sub(r'\(Onsite\)|\(On-site\)|\(Remote\)|\(Hybrid\)', '', role, flags=re.I)
    role = re.sub(r'\s*\[(Summer|Fall|Spring|Winter)\s+20\d\d\]\s*', ' ', role, flags=re.I)
    role = re.sub(r'\s*\((Summer|Fall|Spring|Winter)\s+20\d\d\)\s*$', '', role, flags=re.I)
    role = re.sub(r'\s*\(Summer of 20\d\d\)\s*$', '', role, flags=re.I)
    role = re.sub(
        r'\s*\((?:Summer|Fall|Spring|Winter)(?:\s*/\s*(?:Summer|Fall|Spring|Winter))?\s*20\d\d\)\s*',
        ' ', role, flags=re.I,
    )
    role = re.sub(
        r'\s*\((?:Winter|Spring|Summer|Fall)\s*/\s*(?:Winter|Spring|Summer|Fall)(?:\s*20\d\d)?\)\s*',
        ' ', role, flags=re.I,
    )
    role = re.sub(
        r'\s*\((?:January|Jan|February|Feb|March|Mar|April|Apr|May|June|Jun|July|Jul|'
        r'August|Aug|September|Sep|October|Oct|November|Nov|December|Dec)'
        r'(?:\s*[-–—]\s*(?:January|Jan|February|Feb|March|Mar|April|Apr|May|June|Jun|July|Jul|'
        r'August|Aug|September|Sep|October|Oct|November|Nov|December|Dec))?'
        r'(?:\s+20\d\d)?\)\s*',
        ' ', role, flags=re.I,
    )
    role = re.sub(
        r'\s*[-–—]\s*(Winter|Spring|Summer|Fall)(?:\s*/\s*|\s+)(Winter|Spring|Summer|Fall)?\s*20\d\d.*$',
        '', role, flags=re.I,
    )
    role = re.sub(r'\s*[-–—]\s*(Summer|Fall|Spring|Winter)\s+20\d\d.*$', '', role, flags=re.I)
    role = re.sub(r'\s+(Summer|Fall|Spring|Winter)\s+20\d\d\s*$', '', role, flags=re.I)
    role = re.sub(r'^(Summer|Fall|Spring|Winter)\s+20\d\d\s+', '', role, flags=re.I)
    role = re.sub(r'^20\d\d\s+(Spring|Summer|Fall|Winter)\s+', '', role, flags=re.I)
    role = re.sub(r'^20\d\d\s+(US\s+)?', '', role, flags=re.I)
    role = re.sub(r'\s*[-–—]\s*20\d\d\b.*$', '', role)
    role = re.sub(r'\b20\d\d\b', '', role)
    role = re.sub(r'^NVIDIA 2027 Internships:\s*', '', role, flags=re.I)
    role = re.sub(r'\s*\(R\d+\)\s*$', '', role)
    role = re.sub(r'\s*[-–—]\s*Plus one semester\s*$', '', role, flags=re.I)
    role = re.sub(r'\s*[-–—]\s*Fall\s+20\d\d\s+Start Date\s*$', '', role, flags=re.I)
    role = re.sub(r'\s*\([A-Za-z .]+,\s*[A-Z]{2}\)\s*$', '', role)
    role = re.sub(r'^Intern(?:ship)?\s*[—–\-:]\s*', '', role, flags=re.I)
    role = re.sub(r'^Intern,\s*', '', role, flags=re.I)
    role = re.sub(r'^Summer\s+Intern\s*[—–\-:]\s*', '', role, flags=re.I)
    role = re.sub(r'\s*[&/]\s*New\s*Grads?\b', '', role, flags=re.I)
    role = re.sub(r'\s*[-–—,]?\s*New\s*Grads?\b', '', role, flags=re.I)
    role = re.sub(r'\s*[-–—]\s*\d{3,}\s*$', '', role)
    role = re.sub(
        r'\s*[-–—]\s*[A-Z][a-zA-Z .]+,\s*(?:[A-Z]{2}|[A-Z][a-z]+)\s*$',
        '', role,
    )
    role = re.sub(
        r'\s+(January|Jan|February|Feb|March|Mar|April|Apr|May|June|Jun|'
        r'July|Jul|August|Aug|September|Sep|October|Oct|November|Nov|December|Dec)'
        r'\s*[-–—/]\s*(January|Jan|February|Feb|March|Mar|April|Apr|May|June|Jun|'
        r'July|Jul|August|Aug|September|Sep|October|Oct|November|Nov|December|Dec)\b.*$',
        '', role, flags=re.I,
    )
    role = re.sub(r'\s*\(\s*Winter\s*[-–—]\s*\d+\s*months?\s*\)\s*$', '', role, flags=re.I)
    role = re.sub(
        r'\s+(Summer|Fall|Spring|Winter)\s+(Intern(?:ship)?|Co-?op)\b',
        r' \2', role, flags=re.I,
    )
    if company:
        role = re.sub(
            r'\s*[-–—,:]\s*' + re.escape(company) + r'(?:\s+\w+)?\s*$',
            '', role, flags=re.I,
        )
        role = re.sub(
            r'^' + re.escape(company) + r'\s*[-–—,:]\s*',
            '', role, flags=re.I,
        )
        if company.lower() in role.lower():
            role = re.sub(re.escape(company), '', role, flags=re.I)
    role = re.sub(r'\bCo-op/Intern\b', 'Intern/Co-op', role, flags=re.I)
    role = re.sub(r'\s+', ' ', role).strip(' -–—/')
    if role and not re.search(r'intern|co-?op|student|pathways', role, re.I):
        role = role + ' Intern'
    return role


def classify_season(title):
    """Return (type, season), or None for terms before Winter 2027."""
    t = title.lower()
    if re.search(r'\b(?:winter|spring|summer|fall)\s+2026\b', t) and '2027' not in t:
        return None
    if 'spring 2027' in t:
        return ('offcycle', 'Spring 2027')
    if 'winter 2027' in t:
        return ('offcycle', 'Winter 2027')
    if 'fall 2027' in t:
        return ('offcycle', 'Fall 2027')
    if 'co-op' in t or 'coop' in t or 'co op' in t:
        return ('offcycle', 'Co-op')
    return ('summer', 'Summer 2027')


def listing_exists(listings, url, company, role):
    norm = normalize_url(url) if url else ''
    for existing in listings:
        if norm and existing.get('url') and normalize_url(existing['url']) == norm:
            return True
        if (existing['company'].lower() == company.lower()
                and existing['role'].lower() == role.lower()):
            return True
    return False


def add_listing(listings, entry):
    entry['company'] = COMPANY_ALIASES.get(entry['company'], entry['company'])
    new_url = (entry.get('url') or '').strip()
    if not entry['role'].strip():
        return False
    for existing in listings:
        same_role = (
            existing['company'].lower() == entry['company'].lower()
            and existing['role'].lower() == entry['role'].lower()
        )
        if same_role:
            old_url = (existing.get('url') or '').strip()
            if (
                new_url
                and not is_jobright_url(new_url)
                and is_jobright_url(old_url)
            ):
                existing['url'] = new_url
                return True
            return False
        if (
            new_url
            and existing.get('url')
            and normalize_url(existing['url']) == normalize_url(new_url)
        ):
            return False
    listings.append(entry)
    return True


def title_excluded_by_keyword(title):
    t = title.lower()
    return any(kw in t for kw in EXCLUDE_TITLE_KEYWORDS)


def should_llm_classify_title(title, classifications):
    if title in classifications:
        return False
    if is_ee_title(title) or title_excluded_by_keyword(title):
        if title not in classifications:
            classifications[title] = is_ee_title(title)
        return False
    return True


def candidate_passes_scope(c):
    return is_internship(c['title']) and is_us_or_canada(c['location'])


def resolve_ambiguous_candidates(candidates, classifications, claude_key, gemini_key, gemini_usage,
                                  already_tried_claude=None):
    """Confirm leftover titles. Avoids a second Claude pass for titles already attempted."""
    if not candidates:
        return []
    already_tried_claude = already_tried_claude or set()
    titles = list({c['title'] for c in candidates if c['title'] not in classifications})
    need_claude = [t for t in titles if t not in already_tried_claude]
    if need_claude and claude_key:
        classifications.update(batch_classify_ee_claude(need_claude, claude_key))
    elif titles and gemini_key and not claude_key:
        classifications.update(
            classify_titles_gemini(titles, gemini_key, gemini_usage)
        )
    confirmed = []
    for c in candidates:
        title = c['title']
        llm_result = classifications.get(title)
        if llm_result is True or (llm_result is None and is_ee_title(title)):
            confirmed.append(c)
        elif llm_result is None:
            classifications[title] = False
            print(f'Skip (unclassified): {c["company"]} — {title}')
    return confirmed


def strip_html(html_text):
    """Strip HTML tags and collapse whitespace."""
    text = re.sub(r'<[^>]+>', ' ', html_text or '')
    text = re.sub(r'\s+', ' ', text)
    return text.strip()


def infer_metadata_keywords(text):
    """Cheap keyword pass; avoids Claude when posting language is explicit."""
    if not text:
        return {'sponsorship': 'Unknown', 'citizenship': 'Unknown'}
    t = text.lower()
    sponsorship = 'Unknown'
    citizenship = 'Unknown'
    no_sponsor = (
        'will not sponsor', 'will not provide sponsorship', 'unable to sponsor',
        'no sponsorship', 'not provide sponsorship', 'without immigration sponsorship',
        'must be authorized to work', 'must have authorization to work',
        'eligible to work in the us without sponsorship',
    )
    yes_sponsor = (
        'visa sponsorship available', 'will sponsor', 'provide sponsorship',
        'h-1b', 'h1b visa', 'immigration sponsorship',
    )
    if any(p in t for p in no_sponsor):
        sponsorship = 'No — does NOT offer sponsorship'
    elif any(p in t for p in yes_sponsor):
        sponsorship = 'Yes — sponsorship available'
    cit_req = (
        'u.s. citizenship required', 'us citizenship required', 'must be a u.s. citizen',
        'must be us citizen', 'united states citizen required', 'top secret clearance',
        'ts/sci', 'secret clearance required', 'ability to obtain security clearance',
    )
    if any(p in t for p in cit_req):
        citizenship = 'Yes — U.S. citizenship required'
    elif 'citizenship is not required' in t or 'without regard to citizenship' in t:
        citizenship = 'No'
    return {'sponsorship': sponsorship, 'citizenship': citizenship}


def extract_job_metadata(title, description_text, api_key):
    """Keyword-first; single-job Claude only when batching isn't used."""
    inferred = infer_metadata_keywords(description_text)
    if inferred['sponsorship'] != 'Unknown' and inferred['citizenship'] != 'Unknown':
        return inferred
    if not api_key or not description_text:
        return inferred
    claude = extract_job_metadata_claude(title, description_text, api_key)
    return {
        'sponsorship': (
            claude.get('sponsorship')
            if claude.get('sponsorship') not in (None, 'Unknown') else inferred['sponsorship']
        ),
        'citizenship': (
            claude.get('citizenship')
            if claude.get('citizenship') not in (None, 'Unknown') else inferred['citizenship']
        ),
    }


def sanitize_sponsorship(value):
    v = (value or 'Unknown').strip()
    low = v.lower()
    if low == 'unknown' or low.startswith('no —') or low.startswith('yes —'):
        return v if low != 'unknown' else 'Unknown'
    if low in ('no', 'none', 'false'):
        return 'No — does NOT offer sponsorship'
    if low in ('yes', 'true'):
        return 'Yes — sponsorship available'
    return 'Unknown'


def sanitize_citizenship(value):
    v = (value or 'Unknown').strip()
    low = v.lower()
    if low in ('no', 'unknown'):
        return 'No' if low == 'no' else 'Unknown'
    if low.startswith('yes —') or low.startswith('yes -'):
        return v.replace('yes -', 'Yes —').replace('yes —', 'Yes —') if low.startswith('yes') else v
    if 'citizen' in low:
        return 'Yes — U.S. citizenship required'
    return 'Unknown'


def batch_extract_metadata_claude(candidates, api_key):
    """
    One Haiku call per small batch instead of one call per listing.
    Mutates candidates with sponsorship/citizenship. Skips when keywords suffice.
    """
    if not api_key or not candidates:
        return
    pending = []
    for c in candidates:
        inferred = infer_metadata_keywords(c.get('description', ''))
        c['sponsorship'] = inferred['sponsorship']
        c['citizenship'] = inferred['citizenship']
        if inferred['sponsorship'] == 'Unknown' or inferred['citizenship'] == 'Unknown':
            pending.append(c)
    if not pending:
        return

    batch_size = 8
    for i in range(0, len(pending), batch_size):
        batch = pending[i:i + batch_size]
        parts = []
        for j, c in enumerate(batch):
            desc = strip_html(c.get('description', ''))[:400]
            parts.append(f'{j + 1}. {c["title"]}\n{desc}')
        prompt = (
            'For each job, JSON array of '
            '{"sponsorship":"Yes — sponsorship available"|'
            '"No — does NOT offer sponsorship"|"Unknown",'
            '"citizenship":"Yes — U.S. citizenship required"|"No"|"Unknown"}. '
            'Same order. JSON only.\n' + '\n'.join(parts)
        )
        try:
            raw = _claude_message(api_key, prompt, max_tokens=min(400, 40 * len(batch)))
            parsed = parse_claude_json(raw)
            if not isinstance(parsed, list):
                raise ValueError('expected JSON array')
            for j, c in enumerate(batch):
                if j >= len(parsed) or not isinstance(parsed[j], dict):
                    continue
                meta = parsed[j]
                if c.get('sponsorship') == 'Unknown' and meta.get('sponsorship') not in (None, 'Unknown'):
                    c['sponsorship'] = sanitize_sponsorship(meta.get('sponsorship'))
                if c.get('citizenship') == 'Unknown' and meta.get('citizenship') not in (None, 'Unknown'):
                    c['citizenship'] = sanitize_citizenship(meta.get('citizenship'))
        except Exception as e:
            print(f'Claude metadata batch error (batch {i // batch_size}): {e}')


def batch_classify_ee_claude(titles, api_key):
    """
    Classify a batch of job titles as EE-relevant using Claude Haiku.
    Returns dict of title -> bool. Falls back to keyword matching on error.
    """
    if not api_key or not titles:
        return {}
    results = {}
    batch_size = 40
    for i in range(0, len(titles), batch_size):
        batch = titles[i:i + batch_size]
        numbered = '\n'.join(f'{j + 1}. {t}' for j, t in enumerate(batch))
        prompt = (
            'EE hardware/electrical intern/co-op? '
            'true=EE/hardware/RF/VLSI/ASIC/FPGA/PCB/test/avionics/power/silicon; '
            'false=SWE/DS/ML/ME/civil/business/HR.\n'
            f'{numbered}\n'
            'JSON boolean array only, same order.'
        )
        try:
            # ~1 token per bool + overhead; keep headroom without overpaying
            raw = _claude_message(api_key, prompt, max_tokens=min(256, 24 + 4 * len(batch)))
            parsed = parse_claude_json(raw)
            if not isinstance(parsed, list):
                raise ValueError('expected JSON array')
            for j, title in enumerate(batch):
                if j < len(parsed):
                    results[title] = bool(parsed[j])
        except Exception as e:
            print(f'Claude batch classify error (batch {i // batch_size}): {e}')
    return results


def extract_job_metadata_claude(title, description_text, api_key):
    """Single-listing fallback (prefer batch_extract_metadata_claude)."""
    if not api_key or not description_text:
        return {'sponsorship': 'Unknown', 'citizenship': 'Unknown'}
    truncated = strip_html(description_text)[:400]
    prompt = (
        'JSON only: {"sponsorship":"Yes — sponsorship available"|'
        '"No — does NOT offer sponsorship"|"Unknown",'
        '"citizenship":"Yes — U.S. citizenship required"|"No"|"Unknown"}\n'
        f'{title}\n{truncated}'
    )
    try:
        return parse_claude_json(_claude_message(api_key, prompt, max_tokens=64))
    except Exception as e:
        print(f'Claude metadata error [{title[:50]}]: {e}')
        return {'sponsorship': 'Unknown', 'citizenship': 'Unknown'}


def classify_titles_gemini(titles, api_key, usage):
    if not api_key or usage['count'] >= GEMINI_DAILY_LIMIT:
        return {}
    results = {}
    for title in titles:
        if usage['count'] >= GEMINI_DAILY_LIMIT:
            break
        prompt = (
            'Is the following job title an electrical engineering role '
            '(hardware, EE, RF, analog, power, VLSI, ASIC, FPGA, PCB, test, '
            'signal processing, photonics, radar, avionics, or similar hardware discipline)? '
            'Answer only "yes" or "no".\n\n'
            f'Title: "{title}"'
        )
        try:
            resp = requests.post(
                'https://generativelanguage.googleapis.com/v1beta/models/'
                'gemini-3.8-flash:generateContent?key=' + api_key,
                json={'contents': [{'parts': [{'text': prompt}]}]},
                timeout=15,
            )
            if resp.status_code == 429:
                time.sleep(60)
                continue
            resp.raise_for_status()
            text = resp.json()['candidates'][0]['content']['parts'][0]['text']
            results[title] = text.strip().lower().startswith('yes')
            usage['count'] += 1
            save_gemini_usage(usage)
            time.sleep(GEMINI_DELAY)
        except Exception as e:
            print(f'Gemini error for "{title}": {e}')
    return results


def scrape_greenhouse(company, board_token, seen):
    jobs = []
    try:
        url = f'https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true'
        resp = requests.get(url, timeout=15)
        if resp.status_code == 404:
            print(f'Greenhouse dead board [{company}]: {board_token}')
            return jobs
        resp.raise_for_status()
        for job in resp.json().get('jobs', []):
            title = job.get('title', '')
            location = job.get('location', {}).get('name', '')
            apply_url = job.get('absolute_url', '')
            job_id = str(job.get('id', ''))
            key = f'greenhouse:{board_token}:{job_id}'
            if key in seen or not is_internship(title) or not is_us_or_canada(location):
                continue
            description = strip_html(job.get('content', ''))
            jobs.append({'key': key, 'company': company, 'title': title,
                         'location': location, 'url': apply_url,
                         'description': description})
    except Exception as e:
        print(f'Greenhouse error [{company}]: {e}')
    return jobs


def scrape_lever(company, slug, seen, api_host='api.lever.co'):
    jobs = []
    try:
        url = f'https://{api_host}/v0/postings/{slug}?mode=json'
        resp = requests.get(url, timeout=15)
        if resp.status_code == 404:
            print(f'Lever dead board [{company}]: {slug}')
            return jobs
        resp.raise_for_status()
        for posting in resp.json():
            title = posting.get('text', '')
            location = posting.get('categories', {}).get('location', '')
            apply_url = posting.get('hostedUrl', '')
            job_id = posting.get('id', '')
            key = f'lever:{slug}:{job_id}'
            if key in seen or not is_internship(title):
                continue
            if location and not is_us_or_canada(location):
                continue
            desc_html = posting.get('descriptionHtml', '') or posting.get('description', '')
            lists_html = ' '.join(
                item.get('content', '') for item in posting.get('lists', [])
            )
            description = strip_html(desc_html + ' ' + lists_html)
            loc = normalize_location(location) if location else 'Remote (US)'
            if not location_passes_validation(loc):
                loc = 'Remote (US)'
            jobs.append({'key': key, 'company': company, 'title': title,
                         'location': loc, 'url': apply_url,
                         'description': description})
    except Exception as e:
        print(f'Lever error [{company}]: {e}')
    return jobs


def scrape_ashby(company, ashby_id, seen):
    jobs = []
    try:
        payload = {
            'operationName': 'ApiJobBoardWithTeams',
            'variables': {'organizationHostedJobsPageName': ashby_id},
            'query': (
                'query ApiJobBoardWithTeams($organizationHostedJobsPageName: String!) {'
                '  jobBoard: jobBoardWithTeams(organizationHostedJobsPageName: $organizationHostedJobsPageName) {'
                '    jobPostings { id title locationName isRemote externalLink }'
                '  }'
                '}'
            ),
        }
        resp = requests.post(
            'https://jobs.ashbyhq.com/api/non-user-graphql?op=ApiJobBoardWithTeams',
            json=payload, timeout=15,
        )
        resp.raise_for_status()
        board = (resp.json().get('data') or {}).get('jobBoard') or {}
        postings = board.get('jobPostings') or []
        if not postings and board == {}:
            # null jobBoard from Ashby — skip quietly
            return jobs
        for p in postings:
            title = p.get('title', '')
            location = p.get('locationName', '') or ''
            if p.get('isRemote'):
                location = 'Remote (US)'
            apply_url = (p.get('externalLink') or
                         f'https://jobs.ashbyhq.com/{ashby_id}/{p["id"]}')
            key = f'ashby:{ashby_id}:{p["id"]}'
            if key in seen or not is_internship(title):
                continue
            if location and not is_us_or_canada(location):
                continue
            loc = normalize_location(location) if location else 'Remote (US)'
            if not location_passes_validation(loc):
                loc = 'Remote (US)'
            jobs.append({'key': key, 'company': company, 'title': title,
                         'location': loc, 'url': apply_url})
    except Exception as e:
        print(f'Ashby error [{company}]: {e}')
    return jobs


_WORKDAY_RETRY_BUDGET = [240]


def scrape_workday(company, tenant, site, board_num, seen):
    """Search Workday campus boards with EE/intern keywords and paginate."""
    jobs = []
    base = f'https://{tenant}.wd{board_num}.myworkdayjobs.com'
    endpoint = f'{base}/wday/cxs/{tenant}/{site}/jobs'
    headers = {
        'Content-Type': 'application/json',
        'User-Agent': 'Mozilla/5.0 (compatible; shabajoba-scraper/1.0)',
        'Accept': 'application/json',
    }
    # Keep term list short — each term can cost multiple pages across ~60 boards
    search_terms = ['intern', 'co-op', 'electrical', 'hardware']
    seen_paths = set()
    limit = 20
    max_pages_per_term = 2

    for term in search_terms:
        offset = 0
        for _ in range(max_pages_per_term):
            payload = {
                'appliedFacets': {},
                'limit': limit,
                'offset': offset,
                'searchText': term,
            }
            try:
                resp = requests.post(endpoint, json=payload, headers=headers, timeout=20)
                if resp.status_code == 429 and _WORKDAY_RETRY_BUDGET[0] > 0:
                    wait = min(10, int(resp.headers.get('Retry-After', 5) or 5))
                    _WORKDAY_RETRY_BUDGET[0] -= wait
                    time.sleep(wait)
                    resp = requests.post(endpoint, json=payload, headers=headers, timeout=20)
                if resp.status_code in (404, 403):
                    return jobs  # board gone — skip remaining terms
                if resp.status_code != 200:
                    break
                data = resp.json()
                job_postings = data.get('jobPostings', [])
                if not job_postings:
                    break
                for job in job_postings:
                    title = job.get('title', '')
                    location = normalize_location(
                        job.get('locationsText', '') or job.get('primaryLocationText', '')
                    )
                    external_path = job.get('externalPath', '')
                    if not external_path or external_path in seen_paths:
                        continue
                    seen_paths.add(external_path)
                    if not external_path.startswith('/'):
                        external_path = '/' + external_path
                    # Public boards use /{site}{externalPath} (externalPath already has /job/...)
                    apply_url = f'{base}/{site}{external_path}'
                    key = f'workday:{tenant}:{external_path}'
                    if key in seen or not is_internship(title):
                        continue
                    if location and not is_us_or_canada(location):
                        continue
                    loc = location if location_passes_validation(location) else 'Remote (US)'
                    jobs.append({
                        'key': key,
                        'company': company,
                        'title': title,
                        'location': loc,
                        'url': apply_url,
                    })
                total = data.get('total', 0)
                offset += len(job_postings)
                if offset >= total or len(job_postings) < limit:
                    break
                time.sleep(0.08)
            except Exception as e:
                print(f'Workday error [{company}] "{term}": {e}')
                break
    return jobs


def scrape_smartrecruiters(company, company_id, seen):
    jobs = []
    offset = 0
    limit = 100
    while True:
        try:
            resp = requests.get(
                f'https://api.smartrecruiters.com/v1/companies/{company_id}/postings',
                params={'limit': limit, 'offset': offset},
                timeout=15,
            )
            if resp.status_code in (404, 403):
                break
            resp.raise_for_status()
            data = resp.json()
            postings = data.get('content', [])
            if not postings:
                break
            for p in postings:
                title = p.get('name', '')
                city = p.get('location', {}).get('city', '')
                region = p.get('location', {}).get('region', '')
                country = p.get('location', {}).get('country', '')
                remote = p.get('location', {}).get('remote', False)
                location = f'{city}, {region}' if city and region else city or region or country
                if remote:
                    location = 'Remote (US)'
                job_id = p.get('id', '')
                apply_url = f'https://jobs.smartrecruiters.com/{company_id}/{job_id}'
                key = f'smartrecruiters:{company_id}:{job_id}'
                if key in seen or not is_internship(title):
                    continue
                if country and country.lower() not in ('us', 'ca', 'usa', 'can', 'united states', 'canada', ''):
                    continue
                if location and not is_us_or_canada(location) and not remote:
                    continue
                jobs.append({'key': key, 'company': company, 'title': title,
                             'location': location if location else 'Remote (US)', 'url': apply_url})
            if len(postings) < limit:
                break
            offset += limit
            time.sleep(0.5)
        except Exception as e:
            print(f'SmartRecruiters error [{company}]: {e}')
            break
    return jobs


def scrape_workable(company, slug, seen):
    jobs = []
    try:
        resp = requests.get(
            f'https://apply.workable.com/api/v1/widget/accounts/{slug}',
            headers={'User-Agent': 'Mozilla/5.0'},
            timeout=20,
        )
        if resp.status_code != 200:
            return jobs
        for job in resp.json().get('jobs', []):
            title = job.get('title', '')
            loc = job.get('location', {}) or {}
            country = (loc.get('countryCode') or loc.get('country') or '').lower()
            remote = bool(loc.get('remote', False))
            city = loc.get('city', '') or ''
            region = loc.get('region', '') or ''
            if country and country not in ('us', 'ca', 'usa', 'united states', 'canada') and not remote:
                continue
            if remote and country in ('ca', 'canada'):
                location = 'Remote (Canada)'
            elif remote:
                location = 'Remote (US)'
            elif city and region:
                location = f'{city}, {region}'
            elif city:
                location = city
            else:
                location = 'Remote (US)' if country in ('us', 'usa', '') else (country.upper() if country else 'Remote (US)')
            if not is_internship(title):
                continue
            if location and not is_us_or_canada(location):
                continue
            job_id = job.get('shortcode', job.get('id', ''))
            key = f'workable:{slug}:{job_id}'
            if key in seen:
                continue
            jobs.append({
                'key': key,
                'company': company,
                'title': title,
                'location': location,
                'url': f'https://apply.workable.com/{slug}/j/{job_id}/',
            })
    except Exception as e:
        print(f'Workable error [{company}]: {e}')
    return jobs


def scrape_oracle(company, host, site_number, seen):
    """Oracle HCM Candidate Experience recruiting API."""
    host = host.strip().removeprefix('https://').removeprefix('http://').rstrip('/')
    site_number = str(site_number).strip()
    api_base = (
        f'https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions'
    )
    headers = {'Accept': 'application/json', 'User-Agent': 'Mozilla/5.0'}
    search_terms = [
        'intern', 'internship', 'co-op', 'electrical', 'hardware', 'FPGA', 'ASIC', '2027',
    ]
    jobs = []
    seen_ids = set()
    page_size = 50

    for search_term in search_terms:
        offset = 0
        for _ in range(3):
            finder = (
                f'findReqs;siteNumber={site_number},'
                'facetsList=LOCATIONS;WORK_LOCATIONS;WORKPLACE_TYPES;TITLES;'
                'CATEGORIES;ORGANIZATIONS;JOB_FAMILY;JOB_FUNCTION;WORK_LEVEL;'
                f'WORKER_TYPES,limit={page_size},offset={offset},'
                f'keyword={search_term}'
            )
            try:
                resp = requests.get(
                    api_base,
                    params={
                        'onlyData': 'true',
                        'expand': 'requisitionList.secondaryLocations',
                        'finder': finder,
                    },
                    headers=headers,
                    timeout=30,
                )
                if resp.status_code != 200:
                    break
                data = resp.json()
                items = data.get('items') or []
                block = items[0] if items else {}
                reqs = block.get('requisitionList') or []
                if not reqs:
                    break
                for job in reqs:
                    job_id = str(job.get('Id') or '').strip()
                    if not job_id or job_id in seen_ids:
                        continue
                    title = (job.get('Title') or '').strip()
                    location = normalize_location((job.get('PrimaryLocation') or '').strip())
                    if not title or not is_internship(title):
                        continue
                    if location and not is_us_or_canada(location):
                        continue
                    seen_ids.add(job_id)
                    key = f'oracle:{site_number}:{job_id}'
                    if key in seen:
                        continue
                    url = (
                        f'https://{host}/hcmUI/CandidateExperience/en/sites/'
                        f'{site_number}/job/{job_id}'
                    )
                    jobs.append({
                        'key': key,
                        'company': company,
                        'title': title,
                        'location': location if location else 'Remote (US)',
                        'url': url,
                    })
                total = block.get('TotalJobsCount') or block.get('totalJobsCount')
                offset += len(reqs)
                if total is not None and offset >= int(total):
                    break
                if len(reqs) < page_size:
                    break
                time.sleep(0.2)
            except Exception as e:
                print(f'Oracle error [{company}] "{search_term}": {e}')
                break
    return jobs


def scrape_icims(company, host, seen, keywords=None):
    """Best-effort iCIMS campus search scrape."""
    import html as _html
    keywords = keywords or [
        '2027', 'Intern', 'Internship', 'co-op', 'Electrical', 'Hardware', 'FPGA', 'ASIC',
    ]
    jobs = []
    seen_ids = set()
    base = f'https://{host}'
    headers = {'User-Agent': 'Mozilla/5.0'}

    for keyword in keywords:
        for page in range(0, 3):
            try:
                resp = requests.get(
                    f'{base}/jobs/search',
                    params={
                        'ss': '1',
                        'searchKeyword': keyword,
                        'searchRelation': 'keyword_all',
                        'in_iframe': '1',
                        'pr': str(page),
                    },
                    headers=headers,
                    timeout=20,
                )
                if resp.status_code != 200:
                    break
                html = resp.text
                cards = re.findall(
                    r'<li class="iCIMS_JobCardItem">(.*?)</li>',
                    html,
                    re.S | re.I,
                )
                if not cards:
                    break
                found_new = False
                for card in cards:
                    m = re.search(
                        r'href="(https?://[^"]+/jobs/(\d+)/[^"]+/job)[^"]*"[^>]*'
                        r'class="iCIMS_Anchor"[^>]*title="([^"]+)"',
                        card,
                        re.I,
                    )
                    if not m:
                        m = re.search(
                            r'href="(/jobs/(\d+)/[^"]+/job)[^"]*"[^>]*'
                            r'class="iCIMS_Anchor"[^>]*title="([^"]+)"',
                            card,
                            re.I,
                        )
                    if not m:
                        continue
                    url, job_id, title_attr = m.group(1), m.group(2), m.group(3)
                    if job_id in seen_ids:
                        continue
                    seen_ids.add(job_id)
                    found_new = True
                    title = re.sub(r'^\d+\s*-\s*', '', _html.unescape(title_attr)).strip()
                    h3 = re.search(r'<h3[^>]*>(.*?)</h3>', card, re.S | re.I)
                    if h3:
                        title = re.sub(r'<[^>]+>', '', _html.unescape(h3.group(1))).strip() or title
                    loc_m = re.search(
                        r'Job Locations?</span>.*?<span[^>]*>\s*([^<]+)',
                        card,
                        re.S | re.I,
                    )
                    location = ''
                    if loc_m:
                        raw = loc_m.group(1).strip()
                        parts = []
                        for piece in re.split(r'\s*\|\s*', raw):
                            mm = re.match(r'^US-([A-Z]{2})-(.+)$', piece.strip(), re.I)
                            if mm:
                                parts.append(f'{mm.group(2).strip()}, {mm.group(1).upper()}')
                            else:
                                parts.append(piece.strip())
                        location = normalize_location('; '.join(parts))
                    if not location:
                        location = 'Remote (US)'
                    if url.startswith('/'):
                        url = f'{base}{url}'
                    url = re.sub(r'\?.*$', '', url)
                    key = f'icims:{host}:{job_id}'
                    if key in seen or not is_internship(title):
                        continue
                    if location and not is_us_or_canada(location):
                        continue
                    jobs.append({
                        'key': key,
                        'company': company,
                        'title': title,
                        'location': location,
                        'url': url,
                    })
                if not found_new:
                    break
                time.sleep(0.15)
            except Exception as e:
                print(f'iCIMS error [{company}] "{keyword}" p{page}: {e}')
                if isinstance(e, requests.ConnectionError):
                    return jobs
                break
    return jobs


def get_feed(url, attempts=4):
    for attempt in range(1, attempts + 1):
        try:
            resp = requests.get(url, timeout=60)
            if resp.status_code < 500 or attempt == attempts:
                return resp
        except (requests.ConnectionError, requests.Timeout):
            if attempt == attempts:
                raise
        time.sleep(5 * attempt)


SIMPLIFY_SCHEMA_FEEDS = [
    (
        'simplify',
        'https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/'
        'dev/.github/scripts/listings.json',
    ),
    (
        'vansh',
        'https://raw.githubusercontent.com/vanshb03/Summer2027-Internships/'
        'dev/.github/scripts/listings.json',
    ),
]


def scrape_simplify(seen):
    """Pull Hardware/EE roles from Simplify-schema listings feeds (Simplify, Vansh)."""
    jobs = []
    for source, url in SIMPLIFY_SCHEMA_FEEDS:
        jobs.extend(_scrape_simplify_feed(source, url, seen))
    return jobs


def _scrape_simplify_feed(source, url, seen):
    jobs = []
    try:
        resp = get_feed(url)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        print(f'{source} error: {e}')
        return jobs

    for e in data:
        cat = e.get('category') or ''
        title = (e.get('title') or '').strip()
        company = (e.get('company_name') or '').strip()
        apply_url = (e.get('url') or '').strip()
        locs = e.get('locations') or []
        location = unmash_locations('; '.join(str(x).strip() for x in locs if str(x).strip()))
        active = e.get('active', True)
        if not company or not title:
            continue
        hardware_category = cat in ('Hardware', 'Hardware Engineering')
        if not hardware_category and not is_ee_title(title):
            continue
        title_ok = is_ee_hardware_category_title(title) if hardware_category else is_ee_title(title)
        if not is_internship(title) or not title_ok:
            continue
        if location and not is_us_or_canada(location):
            continue
        terms = ' '.join(e.get('terms') or []).lower()
        if '2026' in terms and '2027' not in terms:
            continue
        if active and apply_url:
            apply_url = unwrap_apply_url(apply_url)
        elif not active:
            apply_url = ''
        if active and not apply_url:
            continue
        key = f"{source}:{e.get('id') or normalize_url(apply_url) or title}"
        if key in seen:
            continue
        jobs.append({
            'key': key,
            'company': company,
            'title': title,
            'location': location if location else 'Remote (US)',
            'url': apply_url,
            'terms': e.get('terms') or [],
            'degrees': e.get('degrees') or [],
            'sponsorship_raw': e.get('sponsorship') or '',
        })
    print(f'{source}: {len(jobs)} EE/hardware candidates')
    return jobs


COMPETITOR_LIST_FEEDS = [
    (
        'chieler',
        'https://raw.githubusercontent.com/Chieler/Summer-2027-SWE-Internships/main/README.md',
    ),
    (
        'zapply',
        'https://raw.githubusercontent.com/zapplyjobs/Internships-2027/main/README.md',
    ),
]

COMPETITOR_URL_BLOCKLIST = re.compile(
    r'zapply\.jobs|dreamworkhq\.com|simplify\.jobs|jobright\.ai|intern-list\.com|'
    r'github\.com|linkedin\.com|shields\.io|utm_source=github',
    re.I,
)


def scrape_competitor_lists(seen):
    jobs = []
    seen_urls = set()
    for source, feed_url in COMPETITOR_LIST_FEEDS:
        try:
            resp = get_feed(feed_url)
            resp.raise_for_status()
            text = resp.text
        except Exception as e:
            print(f'Competitor list error [{source}]: {e}')
            continue
        found = 0
        for line in text.splitlines():
            if not line.startswith('|'):
                continue
            parts = [p.strip() for p in line.strip('|').split('|')]
            if len(parts) < 2:
                continue
            company = re.sub(r'\*\*|`|^↳\s*', '', parts[0]).strip()
            role = re.sub(r'\*\*|`', '', parts[1]).strip()
            if not company or not role or company.lower() in ('company', 'role'):
                continue
            if not is_internship(role) or not is_ee_title(role):
                continue
            urls = re.findall(r'https?://[^\s\)\]\|<>"]+', line)
            apply_url = ''
            for u in urls:
                u = u.rstrip(').,]')
                if COMPETITOR_URL_BLOCKLIST.search(u):
                    continue
                u = unwrap_apply_url(u)
                if not u or is_affiliate_apply_url(u):
                    continue
                apply_url = u
                break
            if not apply_url:
                continue
            norm = normalize_url(apply_url)
            if not norm or norm in seen_urls:
                continue
            location = ''
            for part in parts[2:]:
                clean = re.sub(r'\*\*|`', '', part).strip()
                if re.search(r',\s*[A-Z]{2}\b|Remote|United States|Canada', clean, re.I):
                    location = clean
                    break
            if location and not is_us_or_canada(location):
                continue
            loc = normalize_location(location) if location else 'Remote (US)'
            if not location_passes_validation(loc):
                loc = 'Remote (US)'
            key = f'competitor:{source}:{norm}'
            if key in seen:
                continue
            seen_urls.add(norm)
            jobs.append({
                'key': key,
                'company': company,
                'title': role,
                'location': loc,
                'url': apply_url,
            })
            found += 1
        print(f'Competitor [{source}]: {found} EE candidates')
    return jobs


JOBRIGHT_FEEDS = [
    (
        'jobright',
        'https://raw.githubusercontent.com/jobright-ai/2026-Engineer-Internship/master/README.md',
    ),
]


def scrape_jobright(seen):
    """Jobright EE/hardware rows — keep jobright.ai Apply when no company ATS URL exists."""
    jobs = []
    for source, feed_url in JOBRIGHT_FEEDS:
        try:
            resp = get_feed(feed_url)
            resp.raise_for_status()
            text = resp.text
        except Exception as e:
            print(f'{source} error: {e}')
            continue
        company = ''
        found = set()
        for line in text.splitlines():
            if not line.startswith('|'):
                continue
            parts = [p.strip() for p in line.strip('|').split('|')]
            if len(parts) < 3:
                continue
            m = re.search(r'\[([^\]]+)\]\((https?://[^)\s]+)\)', parts[1])
            if not m:
                continue
            title, apply_url = m.group(1).strip(), m.group(2).strip()
            cm = re.search(r'\[([^\]]+)\]', parts[0])
            if cm:
                company = cm.group(1).strip()
            elif '↳' not in parts[0]:
                company = re.sub(r'\*\*', '', parts[0]).strip()
            if not company or '2027' not in title and '2027' not in line:
                continue
            if not is_internship(title) or not is_ee_title(title):
                continue
            location = parts[2].strip()
            if not is_us_or_canada(location):
                continue
            apply_url = unwrap_apply_url(apply_url, allow_jobright=True)
            if not apply_url:
                continue
            norm = normalize_url(apply_url)
            key = f'{source}:{norm}'
            if key in found:
                continue
            found.add(key)
            if key in seen:
                continue
            jobs.append({
                'key': key,
                'company': company,
                'title': title,
                'location': location,
                'url': apply_url,
            })
        print(f'{source}: {len(found)} EE candidates')
    return jobs


def scrape_usajobs(seen):
    jobs = []
    api_key = os.environ.get('USAJOBS_API_KEY', '')
    email = os.environ.get('USAJOBS_EMAIL', '')
    if not api_key or not email:
        print('USAJOBS: skipping (no API key/email configured)')
        return jobs

    keywords = [
        'electrical engineer intern',
        'hardware engineer intern',
        'electronics engineer intern',
        'rf engineer intern',
        'FPGA intern',
        'ASIC intern',
        'power systems intern',
        'avionics intern',
        'signal processing intern',
        'electrical engineering co-op',
        'pathways electrical',
    ]
    headers = {
        'Authorization-Key': api_key,
        'User-Agent': email,
        'Host': 'data.usajobs.gov',
    }
    seen_usajobs = set()
    for keyword in keywords:
        try:
            resp = requests.get(
                'https://data.usajobs.gov/api/search',
                params={
                    'Keyword': keyword,
                    'ResultsPerPage': 50,
                    'StudentIndicator': 'true',
                },
                headers=headers,
                timeout=15,
            )
            resp.raise_for_status()
            items = (resp.json()
                     .get('SearchResult', {})
                     .get('SearchResultItems', []))
            for item in items:
                mv = item.get('MatchedObjectDescriptor', {})
                title = mv.get('PositionTitle', '')
                apply_url = mv.get('PositionURI', '')
                job_id = mv.get('PositionID', '')
                locations = mv.get('PositionLocation', [])
                location = '; '.join(
                    f'{l.get("CityName", "")}, {l.get("CountrySubDivisionCode", "")}'.strip(', ')
                    for l in locations
                ) if locations else 'Remote (US)'
                key = f'usajobs:{job_id}'
                if key in seen or job_id in seen_usajobs:
                    continue
                seen_usajobs.add(job_id)
                if not is_internship(title) and 'pathways' not in title.lower():
                    continue
                org = mv.get('OrganizationName', 'U.S. Government')
                jobs.append({'key': key, 'company': org, 'title': title,
                             'location': location, 'url': apply_url})
            time.sleep(0.5)
        except Exception as e:
            print(f'USAJOBS error [{keyword}]: {e}')
    return jobs


def load_companies():
    """Load ATS company boards from companies.yml (YAML-driven scraping)."""
    try:
        import yaml
    except ImportError:
        print('PyYAML not installed — using empty company lists')
        return {}
    path = Path('companies.yml')
    if not path.exists():
        print('companies.yml not found')
        return {}
    with open(path) as f:
        return yaml.safe_load(f) or {}


def build_scrape_tasks(seen):
    """Build (fn, args, label) tasks from companies.yml."""
    cfg = load_companies()
    tasks = []

    for e in cfg.get('greenhouse', []):
        tasks.append((scrape_greenhouse, (e['name'], e['slug'], seen), e['name']))
    for e in cfg.get('lever', []):
        tasks.append((
            scrape_lever,
            (e['name'], e['slug'], seen, e.get('api_host', 'api.lever.co')),
            e['name'],
        ))
    for e in cfg.get('ashby', []):
        tasks.append((scrape_ashby, (e['name'], e['slug'], seen), e['name']))
    for e in cfg.get('smartrecruiters', []):
        tasks.append((
            scrape_smartrecruiters,
            (e['name'], e['identifier'], seen),
            e['name'],
        ))
    for e in cfg.get('workday', []):
        tasks.append((
            scrape_workday,
            (e['name'], e['tenant'], e['site'], str(e.get('board_num', '1')), seen),
            e['name'],
        ))
    for e in cfg.get('workable', []):
        tasks.append((scrape_workable, (e['name'], e['slug'], seen), e['name']))
    for e in cfg.get('oracle', []):
        tasks.append((
            scrape_oracle,
            (e['name'], e['host'], e['site'], seen),
            e['name'],
        ))
    for e in cfg.get('icims', []):
        tasks.append((
            scrape_icims,
            (e['name'], e['host'], seen, e.get('keywords')),
            e['name'],
        ))
    return tasks


def main():
    claude_key = os.environ.get('ANTHROPIC_API_KEY', '')
    gemini_key = os.environ.get('GEMINI_API_KEY', '')

    listings = load_json(LISTINGS_FILE, [])
    seen = load_json(SEEN_FILE, {})
    classifications = load_json(CLASSIFICATIONS_FILE, {})
    location_cache = load_json(LOCATION_CACHE_FILE, {})
    gemini_usage = load_gemini_usage()

    today = datetime.date.today().isoformat()
    candidates = []

    tasks = build_scrape_tasks(seen)
    print(f'Scraping {len(tasks)} ATS boards ...')

    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = {
            pool.submit(fn, *args): label
            for fn, args, label in tasks
        }
        for future in as_completed(futures):
            company = futures[future]
            try:
                found = future.result()
                if found:
                    print(f'  {company}: {len(found)} candidates')
                    candidates.extend(found)
            except Exception as e:
                print(f'  {company} error: {e}')

    print('=== USAJOBS ===')
    usajobs_found = scrape_usajobs(seen)
    candidates.extend(usajobs_found)
    if usajobs_found:
        print(f'  USAJOBS: {len(usajobs_found)} candidates')

    print('=== SimplifyJobs Hardware/EE ===')
    simplify_found = scrape_simplify(seen)
    candidates.extend(simplify_found)

    print('=== Competitor EE lists ===')
    competitor_found = scrape_competitor_lists(seen)
    candidates.extend(competitor_found)

    print('=== Jobright EE ===')
    candidates.extend(scrape_jobright(seen))

    print(f'\nTotal candidates: {len(candidates)}')

    in_scope = [c for c in candidates if candidate_passes_scope(c)]
    out_scope = len(candidates) - len(in_scope)
    if out_scope:
        print(f'Out of scope (not intern/co-op or not US/Canada): {out_scope}')

    titles_to_classify = list({
        c['title'] for c in in_scope
        if should_llm_classify_title(c['title'], classifications)
    })
    claude_titles_tried = set()

    if titles_to_classify and claude_key:
        print(f'Classifying {len(titles_to_classify)} titles with LLM ...')
        new_cls = batch_classify_ee_claude(titles_to_classify, claude_key)
        classifications.update(new_cls)
        claude_titles_tried.update(titles_to_classify)
        # Only persist titles Claude answered — never blacklist on API blips
        save_json(CLASSIFICATIONS_FILE, classifications)
    elif titles_to_classify and gemini_key:
        print(f'Classifying {len(titles_to_classify)} titles with Gemini (fallback) ...')
        new_cls = classify_titles_gemini(titles_to_classify, gemini_key, gemini_usage)
        classifications.update(new_cls)
        save_json(CLASSIFICATIONS_FILE, classifications)

    confirmed = []
    ambiguous = []
    for c in in_scope:
        title = c['title']
        keyword_match = is_ee_title(title)
        llm_result = classifications.get(title)

        if llm_result is True or (llm_result is None and keyword_match):
            confirmed.append(c)
        elif llm_result is False:
            pass
        elif llm_result is None and not keyword_match and (claude_key or gemini_key):
            ambiguous.append(c)
        elif llm_result is None and not keyword_match:
            print(f'Skip (no LLM): {c["company"]} — {title}')

    if ambiguous:
        print(f'Ambiguous after first pass: {len(ambiguous)} — resolving without re-billing Claude')
        confirmed.extend(
            resolve_ambiguous_candidates(
                ambiguous, classifications, claude_key, gemini_key, gemini_usage,
                already_tried_claude=claude_titles_tried,
            )
        )
        save_json(CLASSIFICATIONS_FILE, classifications)

    print(f'Confirmed for add: {len(confirmed)}')

    # Only spend Claude on listings we are actually about to insert
    to_add = []
    for c in confirmed:
        role = sanitize_listing_role(c['company'], c['title'])
        if listing_exists(listings, c['url'], c['company'], role):
            continue
        c['_role'] = role
        to_add.append(c)

    # Metadata Claude only when there is description text to read
    need_meta = [c for c in to_add if c.get('description')]
    if need_meta and claude_key:
        batch_extract_metadata_claude(need_meta, claude_key)
    for c in to_add:
        if 'sponsorship' not in c:
            inferred = infer_metadata_keywords(c.get('description', ''))
            c['sponsorship'] = inferred['sponsorship']
            c['citizenship'] = inferred['citizenship']

    added = 0
    added_keys = set()
    needs_loc_llm = [
        c['location'] for c in to_add
        if not location_passes_validation(normalize_location(c['location']))
    ]
    if needs_loc_llm and claude_key:
        batch_normalize_locations_claude(needs_loc_llm, claude_key, location_cache)

    for c in to_add:
        classified = classify_season(c['title'])
        # Prefer Simplify term metadata when present
        terms = c.get('terms') or []
        joined = ' '.join(terms).lower()
        if classified is None or ('2026' in joined and '2027' not in joined):
            continue  # terms before Winter 2027 are out of scope
        listing_type, season = classified
        if terms:
            if 'summer 2027' in joined:
                listing_type, season = 'summer', 'Summer 2027'
            elif 'winter 2027' in joined:
                listing_type, season = 'offcycle', 'Winter 2027'
            elif 'spring 2027' in joined:
                listing_type, season = 'offcycle', 'Spring 2027'
            elif 'co-op' in joined or 'coop' in joined:
                listing_type, season = 'offcycle', 'Co-op'
        role = c.get('_role') or sanitize_listing_role(c['company'], c['title'])
        education = infer_education(c['title'])
        degrees = c.get('degrees') or []
        if degrees:
            parts = []
            joined = ' '.join(d.lower() for d in degrees)
            if 'bachelor' in joined or 'undergrad' in joined:
                parts.append('Undergrad')
            if 'master' in joined:
                parts.append('Masters')
            if 'phd' in joined or 'doctor' in joined:
                parts.append('PhD')
            if parts:
                education = '; '.join(parts)
        sponsorship = c.get('sponsorship', 'Unknown')
        raw_sp = (c.get('sponsorship_raw') or '').lower()
        if raw_sp:
            if 'does not' in raw_sp or raw_sp in ('no', 'unavailable'):
                sponsorship = 'No — does NOT offer sponsorship'
            elif 'available' in raw_sp or raw_sp == 'yes':
                sponsorship = 'Yes — sponsorship available'
        location = resolve_location(c['location'], location_cache)
        if not location:
            print(
                f'Skip (bad location after normalize): '
                f'{c["company"]} — {c["title"]} ({c["location"]!r})'
            )
            continue
        raw_url = (c.get('url') or '').strip()
        apply_url = unwrap_apply_url(raw_url, allow_jobright=True)
        if raw_url and not apply_url:
            print(f'Skip (blocked apply URL): {c["company"]} — {c["title"]}')
            continue
        entry = {
            'company': c['company'],
            'role': role,
            'location': location,
            'type': listing_type,
            'season': season,
            'education': education,
            'url': apply_url,
            'sponsorship': sponsorship,
            'citizenship': c.get('citizenship', 'Unknown'),
            'date_added': today,
        }
        violations = validate_entry(entry)
        if violations:
            reasons = '; '.join(r for _, _, r in violations)
            print(f'Skip (validation): {c["company"]} — {role} ({reasons})')
            continue
        if validate_duplicate_urls(listings + [entry]):
            print(f'Skip (duplicate URL): {c["company"]} — {role}')
            continue
        if add_listing(listings, entry):
            added += 1
            added_keys.add(c['key'])
            print(f'Added: {c["company"]} — {c["title"]}')

    if added:
        save_json(LISTINGS_FILE, listings)
        subprocess.run(['python3', '.github/scripts/rebuild_readme.py'], check=True)

    retry_keys = {c['key'] for c in to_add} - added_keys
    for c in candidates:
        if c['key'] not in retry_keys:
            seen[c['key']] = today

    save_json(CLASSIFICATIONS_FILE, classifications)
    save_json(LOCATION_CACHE_FILE, location_cache)
    save_json(SEEN_FILE, seen)
    if gemini_key:
        save_gemini_usage(gemini_usage)
    print(f'Done. Added {added} new listings.')


if __name__ == '__main__':
    main()
