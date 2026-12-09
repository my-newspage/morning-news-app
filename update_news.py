"""Focused public RSS brief; no credentials or AI summary service required."""
import datetime as dt
import email.utils
import hashlib
import html
import json
import pathlib
import re
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).parent
JST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime.now(JST)
PATH = ROOT / 'data/news.json'
EXCLUDE = re.compile(r'クイズ|占い|ランキング|まとめ|一覧|求人|レディース|ウィメンズ|女性限定|婦人服|写真\d+/\d+', re.I)
LANES = [
    ('金融市場', '', '(日銀 OR FRB OR 金利 OR 株式市場 OR 債券市場) (site:reuters.com OR site:nikkei.com OR site:boj.or.jp) when:3d', 2, ''),
    ('世界情勢', '', '(国際情勢 OR 世界経済 OR 外交 OR ウクライナ OR 気候会議) (site:reuters.com OR site:nhk.or.jp) when:3d', 2, ''),
    ('不動産', '', '(住宅 OR マンション OR 再開発 OR 地価) site:re-port.net when:5d', 3, ''),
]

def get(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 MorningNewsReader/2.0'})
    with urllib.request.urlopen(req, timeout=25) as response:
        return response.read()

def feed(query):
    url = 'https://news.google.com/rss/search?' + urllib.parse.urlencode(
        {'q': query, 'hl': 'ja', 'gl': 'JP', 'ceid': 'JP:ja'})
    return ET.fromstring(get(url)).findall('./channel/item')

def fashion_articles():
    found = []
    # Both sources link to the original article and provide its actual thumbnail.
    try:
        page = get('https://www.houyhnhnm.jp/news/').decode('utf-8', 'ignore')
        cards = re.finditer(r'<a href="(https://www\.houyhnhnm\.jp/news/\d+/)"[^>]*>\s*<div class="img">\s*<img data-original="([^"]+)" alt="([^"]+)".*?<time[^>]+data-time="([^"]+)"', page, re.S)
        for card in cards:
            url, image, title, stamp = card.groups()
            published = dt.datetime.fromisoformat(stamp).astimezone(JST)
            if NOW - published > dt.timedelta(days=7) or EXCLUDE.search(title):
                continue
            found.append(make_fashion(html.unescape(title), url, 'HOUYHNHNM', published, image, ''))
    except Exception as exc:
        print(f'Fashion source error HOUYHNHNM: {exc}')
    try:
        items = ET.fromstring(get('https://www.fashionsnap.com/rss.xml')).findall('./channel/item')
        for item in items:
            title = html.unescape(item.findtext('title') or '').strip()
            url = item.findtext('link') or ''
            if not title or not url or EXCLUDE.search(title):
                continue
            published = email.utils.parsedate_to_datetime(item.findtext('pubDate')).astimezone(JST)
            if NOW - published > dt.timedelta(days=7):
                continue
            description = html.unescape(item.findtext('description') or '')
            match = re.search(r'<img[^>]+src="(https://[^"]+)"', description)
            if not match:
                continue
            summary = re.sub(r'\s+', ' ', re.sub('<[^>]+>', ' ', description)).strip()
            summary = summary.replace('このコンテンツは FASHIONSNAP が配信しています。', '').strip()
            article = make_fashion(title, url, 'FASHIONSNAP', published, match.group(1), summary[:180])
            article['_display_summary'] = summary
            found.append(article)
    except Exception as exc:
        print(f'Fashion source error FASHIONSNAP: {exc}')
    # Additional editorial feeds, with links to each publisher's own article.
    # Mastered limits the main feed to 10 items; keep a bounded three-page window.
    for source, url in [('HYPEBEAST Japan','https://hypebeast.com/jp/feed'),
                        ('Mastered','https://mastered.jp/feed/'),
                        ('Mastered','https://mastered.jp/feed/?paged=2'),
                        ('Mastered','https://mastered.jp/feed/?paged=3')]:
        try:
            items = ET.fromstring(get(url)).findall('./channel/item')
            for item in items[:80]:
                title = html.unescape(item.findtext('title') or '').strip()
                link = (item.findtext('link') or '').strip()
                if not title or not link or EXCLUDE.search(title):
                    continue
                try:
                    published = email.utils.parsedate_to_datetime(item.findtext('pubDate')).astimezone(JST)
                except (TypeError,ValueError):
                    continue
                if published > NOW + dt.timedelta(hours=1) or NOW-published > dt.timedelta(days=7):
                    continue
                description = html.unescape(item.findtext('description') or '')
                body = html.unescape(item.findtext('{http://purl.org/rss/1.0/modules/content/}encoded') or '') if source == 'Mastered' else ''
                details = re.sub(r'\s+', ' ', re.sub('<[^>]+>', ' ', body or description)).strip()
                summary = details[:180]
                media = item.find('{http://search.yahoo.com/mrss/}content')
                enclosure = item.find('enclosure')
                match = re.search(r'<img[^>]+\ssrc="(https://[^"]+)', body or description)
                image = (media.get('url') if media is not None else '') or (enclosure.get('url') if enclosure is not None else '') or (match.group(1) if match else '')
                if not image:
                    continue
                article = make_fashion(title, link, source, published, html.unescape(image), summary)
                article['_details'] = details[:650]
                found.append(article)
        except Exception as exc:
            print(f'Fashion source error {source} ({url}): {exc}')
    return sorted(found, key=lambda a: a['published'], reverse=True)

def make_fashion(title, url, source, published, image, summary):
    return {'id': hashlib.sha256(url.encode()).hexdigest()[:18], 'date': NOW.strftime('%Y-%m-%d'),
            'category': 'ファッション', 'title': title, 'summary': summary, 'url': url,
            'image': image, 'source': source, 'published': published.strftime('%Y-%m-%d %H:%M'),
            'impact': '価格・発売日・在庫は元記事とブランド公式情報で確認してください。'}

def fit_fashion_summary(excerpt, limit=180):
    excerpt = excerpt.strip()
    if len(excerpt) <= limit and not excerpt.endswith(('…', '...')):
        return excerpt
    # Match Japanese sentence marks rather than periods in brands or numbers.
    ends = re.finditer(r'''[。！？]+[」』）】”’]*(?![」』）】”’！？。])''', excerpt)
    end = max((match.end() for match in ends if match.end() <= limit), default=0)
    if end:
        return excerpt[:end]
    return excerpt if len(excerpt) <= limit else excerpt[:limit - 1].rstrip(' …') + '…'

def article_summary(article, excerpt):
    if article['source'] != 'HOUYHNHNM':
        article['summary'] = fit_fashion_summary(excerpt)
        return
    try:
        page = get(article['url']).decode('utf-8', 'ignore')
        match = re.search(r'<meta\s+name="description"[^>]+content="([\s\S]*?)"\s*/?>', page)
        if match:
            excerpt = re.sub(r'\s+', ' ', html.unescape(match.group(1))).strip()
            article['summary'] = fit_fashion_summary(excerpt)
    except Exception as exc:
        print(f'Article summary error {article["url"]}: {exc}')
    if not article['summary']:
        article['summary'] = '商品の詳細は元記事をご覧ください。'

def parse(item, category, pattern):
    title = html.unescape(item.findtext('title') or '').strip()
    link = (item.findtext('link') or '').strip()
    source = item.find('source')
    publisher = source.text.strip() if source is not None and source.text else 'Google News RSS'
    if not title or not link or EXCLUDE.search(title):
        return None
    topic = title.rsplit(' - ', 1)[0]
    required = {
        '金融市場': r'株|金利|銀行|為替|円相場|FRB|日銀|債券|市場|インフレ|投資',
        '世界情勢': r'戦争|外交|政府|首脳|国連|気候|COP|ウクライナ|ロシア|イラン|紛争|安全保障',
        '不動産': r'住宅|マンション|賃貸|地価|再開発|オフィス|用地|戸建|物流施設',
    }
    if category in required and not re.search(required[category], topic, re.I):
        return None
    if category == '世界情勢' and re.search(r'スポーツ|Ｗ杯|W杯|サッカー|スキー', topic, re.I):
        return None
    allowed = {
        '金融市場': ('Reuters', 'ロイター', '日本経済新聞', '日本銀行'),
        '世界情勢': ('Reuters', 'ロイター', 'NHK'),
        '不動産': ('R.E.port', '不動産流通研究所'),
    }
    if category in allowed and not any(name.lower() in publisher.lower() for name in allowed[category]):
        return None
    try:
        published = email.utils.parsedate_to_datetime(item.findtext('pubDate')).astimezone(JST)
    except (TypeError, ValueError):
        return None
    if published > NOW + dt.timedelta(hours=1) or NOW - published > dt.timedelta(days=7):
        return None
    description = html.unescape(re.sub('<[^>]+>', ' ', item.findtext('description') or ''))
    summary = re.sub(r'\s+', ' ', description).strip()[:260] or '見出しと出典を確認してください。'
    return {
        'id': hashlib.sha256((title + '|' + link).encode()).hexdigest()[:18],
        'date': NOW.strftime('%Y-%m-%d'), 'category': category, 'title': title,
        'summary': summary, 'url': link, 'source': publisher,
        'published': published.strftime('%Y-%m-%d %H:%M'),
        'impact': '価格・発売日・販売店・在庫はリンク先の公式情報で確認してください。' if category == 'ファッション' else '詳細は出典で確認してください。',
    }


FASHION_LANES = [
    ('靴', 2, r'スニーカー|シューズ|靴|ローファー|ブーツ|サンダル|モックシューズ|オールスター|\bSneakers?\b'),
    ('小物', 1, r'バッグ|財布|ウォレット|腕時計|帽子|キャップ|ニット帽|ビーニー|Beanie|眼鏡|サングラス|アイウェア|ネックレス|指輪'),
    ('服', 1, r'ジャケット|ニット|スウェット|シャツ|コート|パンツ|ジーンズ|フーディー|Tシャツ')]
FASHION_PROFILE = re.compile(r'香水|パフューム|フレグランス|コスメ|インタビュー|愛用品|私物|着こなし|スナップ|ピックアップトラック|ランドローバー|自動車|バイク|映画', re.I)
FASHION_GENERIC_PRODUCT = re.compile(r'アイテム|ラインアップ|コレクション|ラインナップ|新作|別注|新色', re.I)
FASHION_RELEASE = re.compile(r'発売|販売|新作|新登場|登場|新色|コラボ|別注|ローンチ|限定|再販|値下げ|セール', re.I)

def fashion_lane(article):
    title = article['title']
    details = article.get('_details') or article.get('summary', '')
    if FASHION_PROFILE.search(title) or EXCLUDE.search(title):
        return None
    if not FASHION_RELEASE.search(title + ' ' + details):
        return None
    # Classify by the first named product. A later mention of shoes must
    # not take over a headline that leads with bags or clothing.
    for text in (title, details if FASHION_GENERIC_PRODUCT.search(title) else ''):
        matches = [(match.start(), lane) for lane, _, pattern in FASHION_LANES
                   if (match := re.search(pattern, text, re.I))]
        if matches:
            return min(matches, key=lambda hit: hit[0])[1]
    return None


FASHION_IDENTIFIED_RELEASES = (
    # The same dated launch appeared under three publisher/day combinations.
    ('thisisneverthat-timberland-tnt-classic-3eye-20261204',
     dt.date(2026, 12, 4),
     re.compile(r'\bthisisneverthat\s*(?:[x×]|と)\s*timberland(?![a-z0-9])'),
     re.compile(r'\btnt classic 3[- ]eye lug boat shoe(?![a-z0-9])')),
)

def fashion_release_key(article):
    def norm(text):
        return ' '.join(unicodedata.normalize('NFKC', text).casefold()
                        .replace('®', '').replace('‐', '-').split())
    title = norm(article.get('title', ''))
    text = norm(' '.join(article.get(key, '') for key in ('title', 'summary', '_details')))
    try:
        edition_day = dt.date.fromisoformat(article.get('date', ''))
    except ValueError:
        return None
    for key, release_day, pair, model in FASHION_IDENTIFIED_RELEASES:
        if abs((edition_day - release_day).days) <= 7 and pair.search(title) and model.search(text):
            return key
    return None

try:
    old = json.loads(PATH.read_text(encoding='utf-8')).get('articles', [])
except (FileNotFoundError, ValueError):
    old = []
seen = {a['id'] for a in old if a.get('date') != NOW.date().isoformat()}
seen_fashion_urls = {a.get('url', '').rstrip('/') for a in old
                     if a.get('category') == 'ファッション' and a.get('date') != NOW.date().isoformat()}
seen_fashion_releases = {key for article in old
                         if article.get('category') == 'ファッション'
                         and article.get('date') != NOW.date().isoformat()
                         and (key := fashion_release_key(article))}
new = []
fashion = fashion_articles()
for lane, quota, _ in FASHION_LANES:
    count = 0
    for article in fashion:
        release = fashion_release_key(article)
        if (release in seen_fashion_releases or article['id'] in seen or article['url'].rstrip('/') in seen_fashion_urls
                or fashion_lane(article) != lane):
            continue
        excerpt = article.get('_display_summary', article.get('_details', article['summary']))
        article = {key: value for key, value in article.items() if key not in ('_details', '_display_summary')}
        article_summary(article, excerpt)
        new.append(article)
        seen.add(article['id'])
        seen_fashion_urls.add(article['url'].rstrip('/'))
        if release:
            seen_fashion_releases.add(release)
        count += 1
        if count >= quota:
            break
def rss_story_key(article):
    def normalize(text):
        return ' '.join(unicodedata.normalize('NFKC', text).casefold().split())

    # Google RSS may wrap the same publisher headline in multiple redirect URLs.
    return article['category'], normalize(article['source']), normalize(article['title'])


seen_rss = set()
for category, lane, query, quota, pattern in LANES:
    try:
        candidates = [parse(item, category, pattern) for item in feed(query)]
    except Exception as exc:
        print(f'Feed error {category}/{lane}: {exc}')
        continue
    candidates = sorted((a for a in candidates if a), key=lambda a: a['published'], reverse=True)
    count = 0
    for article in candidates:
        key = rss_story_key(article)
        if article['id'] in seen or key in seen_rss:
            continue
        new.append(article)
        seen.add(article['id'])
        seen_rss.add(key)
        count += 1
        if count >= quota:
            break

cutoff = (NOW.date() - dt.timedelta(days=60)).isoformat()
articles = new + [a for a in old if cutoff <= a.get('date', '') < NOW.date().isoformat()]
sales = []
if dt.date(2026, 11, 20) <= NOW.date() <= dt.date(2026, 11, 26):
    sales = [
        {'title': 'ユニクロ感謝祭', 'summary': '11月20〜26日開催。メンズのヒートテック、フリースなどが対象。サイズ別在庫は公式ページで確認。', 'url': 'https://www.uniqlo.com/jp/ja/special-feature/kanshasai'},
        {'title': 'GU感謝祭', 'summary': '11月20〜26日開催。メンズ冬物などがアプリ会員向け特価。価格・在庫は公式ページで確認。', 'url': 'https://www.gu-global.com/jp/ja/feature/special/men?tagCategory=outer'},
    ]
PATH.write_text(json.dumps({'updated_at': NOW.strftime('%Y-%m-%d %H:%M'), 'articles': articles,
                            'sales': sales, 'today_count': len(new)}, ensure_ascii=False, indent=2), encoding='utf-8')
print(f'Added {len(new)} articles; fashion {sum(a["category"] == "ファッション" for a in new)}')

