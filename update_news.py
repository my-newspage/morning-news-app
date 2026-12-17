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
# Keep category keys stable for existing saved/archived articles.
LANES = [
    ('金融市場', [
        '(企業物価 OR 物価 OR 賃上げ OR 米価 OR 景気 OR GDP OR 日銀 OR 為替介入 OR 長期金利)',
        '(予算案 OR 税制改正 OR 消費税 OR 社会保障 OR 経済対策 OR 閣議決定 OR 国会 OR 半導体)',
    ], 'site:reuters.com OR site:nikkei.com OR site:nhk.or.jp OR site:boj.or.jp', 3, 3),
    ('世界情勢', [
        '(首脳会談 OR 外交 OR 選挙 OR 停戦 OR 国連 OR NATO OR G20 OR EU)',
        '(関税 OR 貿易 OR 世界経済 OR IMF OR FRB OR ECB OR 国際協定 OR 経済制裁)',
    ], 'site:reuters.com OR site:nhk.or.jp OR site:nikkei.com', 3, 3),
    ('不動産', [
        '(住宅 OR マンション OR 地価 OR 再開発 OR 賃料)',
    ], 'site:re-port.net', 1, 5),
]
RSS_TOPICS = {
    '重大ニュース': r'(?:地震|津波|洪水|豪雨|台風|山火事|噴火|崩落|列車事故|航空機事故|墜落|爆発|大規模停電|武力衝突|侵攻|空爆|クーデター|非常事態)',
    '金融市場': r'日銀|日本銀行|株価|株式|金利|為替|円相場|円安|円高|債券|国債|物価|インフレ|米価|コメ価格|賃上げ|春闘|賃金|景気|経済対策|GDP|税制|減税|増税|消費税|国会|衆院|参院|予算|与党|内閣|閣議|社会保障|半導体|設備投資|個人消費',
    '世界情勢': r'外交|首脳|会談|選挙|国連|国際協定|関税|貿易|停戦|外交交渉|経済制裁|NATO|G20|G7|EU|IMF|FRB|FOMC|ECB|世界経済|米中|中東',
    '不動産': r'住宅|マンション|賃貸|家賃|地価|再開発|不動産|賃料|戸建|オフィス',
}
DOMESTIC_ANCHOR = r'日本(?!経済新聞)|国内|日銀|円相場|円安|円高|介入|財務相|日米|賃上げ|国会|衆院|参院|税制改正|閣議'
FOREIGN_ANCHOR = r'米(?:国|中|政権|連邦|財務|大統領|株|経済|金利)|FRB|FOMC|欧州|独仏|ECB|中国|英国|韓国|台湾|豪州|アジア|ロシア|ウクライナ|中東|EU|IMF|NATO|トランプ'
PROPERTY_PRIORITY = (
    ('housing-market', r'住宅価格|マンション.*(?:価格|成約|取引|発売)|成約件数|住宅着工'),
    ('land-prices', r'地価|地価公示'),
    ('housing-policy', r'住宅.*(?:補助|支援|政策|税制)|住宅ローン減税|マンション管理.*(?:法|制度)'),
    ('housing-rent', r'賃貸.*(?:賃料|家賃)|家賃'),
    ('local-redevelopment', r'(?:神奈川|横浜|川崎|横須賀|首都圏).*(?:再開発|住宅整備)'),
)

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

# Verified original publication date for a resurfaced Jiji wire article.
KNOWN_MAJOR_ARTICLE_DATES = {
    "/rss/articles/CBMiXkFVX3lxTFBlNkRIM3NhZ1BLWlRrdG9vLUJnSUhDYWpHd0R3cVNPWnRHTS1KeVRSOWczaDl3S0VBZjN3ZjFaMmtvVjhFM2dYR2w0bXlkZkJFVGs0NC1DVXcxREswemc": dt.date(2026, 8, 5),
}

def major_publisher_date(link, title, publisher):
    parts = urllib.parse.urlsplit(link)
    host = (parts.hostname or '').lower()
    if host == 'news.google.com' and parts.path in KNOWN_MAJOR_ARTICLE_DATES:
        return KNOWN_MAJOR_ARTICLE_DATES[parts.path]
    if '時事通信' in publisher and re.fullmatch(r'台風接近熊本に警戒呼び掛け熊本震度7',
                                           re.sub(r'[\W_]+', '', normalize(title))):
        return dt.date(2026, 8, 5)
    # Use a dated publisher article, not the date of the event it reports.
    if host == 'reuters.com' or host.endswith('.reuters.com'):
        match = re.search(r'-(\d{4}-\d{2}-\d{2})/?$', parts.path)
        if match:
            try:
                return dt.date.fromisoformat(match.group(1))
            except ValueError:
                pass
    return None

def parse(item, category):
    title = html.unescape(item.findtext('title') or '').strip()
    link = (item.findtext('link') or '').strip()
    source = item.find('source')
    publisher = source.text.strip() if source is not None and source.text else 'Google News RSS'
    if not title or not link or EXCLUDE.search(title):
        return None
    topic = headline(title, publisher)
    norm = normalize(topic)
    if not re.search(RSS_TOPICS[category], norm, re.I):
        return None
    if category == '金融市場' and (
            re.search(r'適時開示|日経会社情報|(?:県|市|町|村)議会|(?:県|市|町|村)長選|^[^、]{1,12}(?:県|市|町|村)[、,].{0,20}予算', norm)
            or (re.search(FOREIGN_ANCHOR, norm, re.I) and not re.search(DOMESTIC_ANCHOR, norm))):
        return None
    if category == '世界情勢' and (re.search(r'スポーツ|W杯|サッカー|スキー', norm, re.I) or re.search(r'知事選|市長選|県議選|都議選|市議選|(?:県|市|町|村)議会', norm) or rss_event(norm) == 'jp-fx-intervention'):
        return None
    if category == '重大ニュース' and (not re.search(r'(?:死亡|死者|犠牲|行方不明|負傷|被害|避難|マグニチュード|震度[５６７567]|大規模|壊滅|緊急|発生|警報|侵攻|空爆|クーデター|非常事態)', norm, re.I) or re.search(r'訓練|想定|過去の|周年|映画|ドラマ|備え|予測', norm)):
        return None
    allowed = {
        '重大ニュース': ('Reuters', 'ロイター', 'NHK', '日本経済新聞', '共同通信', 'BBC', '時事通信'),
        '金融市場': ('Reuters', 'ロイター', '日本経済新聞', '日本銀行', 'NHK'),
        '世界情勢': ('Reuters', 'ロイター', 'NHK', '日本経済新聞'),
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
    if category == '重大ニュース':
        source_date = major_publisher_date(link, topic, publisher)
        if source_date is not None and not -1 <= (NOW.date() - source_date).days <= 7:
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
    ('靴', 1, r'スニーカー|シューズ|靴|ローファー|ブーツ|サンダル|モックシューズ|オールスター|\bSneakers?\b'),
    ('小物', 1, r'バッグ|財布|ウォレット|腕時計|帽子|キャップ|ニット帽|ビーニー|Beanie|眼鏡|サングラス|アイウェア|ネックレス|指輪'),
    ('服', 1, r'ジャケット|ニット|スウェット|シャツ|コート|パンツ|ジーンズ|フーディー|Tシャツ')]
FASHION_PROFILE = re.compile(r'香水|パフューム|フレグランス|コスメ|インタビュー|愛用品|私物|着こなし|スナップ|ピックアップトラック|ランドローバー|自動車|バイク|映画', re.I)
FASHION_GENERIC_PRODUCT = re.compile(r'アイテム|ラインアップ|コレクション|ラインナップ|新作|別注|新色', re.I)
FASHION_RELEASE = re.compile(r'発売|販売|新作|新登場|登場|新色|コラボ|別注|ローンチ|限定|再販|値下げ|セール|ドロップ|リリース', re.I)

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

def normalize(text):
    return ' '.join(unicodedata.normalize('NFKC', text).casefold().split())

def headline(title, publisher):
    suffix = ' - ' + publisher
    return title[:-len(suffix)] if title.casefold().endswith(suffix.casefold()) else title

def rss_event(title):
    # Narrow recurring headline families, not broad topics like "rates".
    if re.search(r'為替介入|円買い介入|円売り介入|(?:円安|円相場).{0,30}介入|(?:円安|為替).{0,25}(?:けん制|警告)', title):
        return 'jp-fx-intervention'
    if (re.search(r'^債券(?:寄り付き|引け|前引け)', title)
            or (re.search(r'長期金利.{0,15}(?:%|割れ|上昇|低下|上回|下回)', title)
                and (re.search(r'国内|日本', title) or not re.search(FOREIGN_ANCHOR, title, re.I)))):
        return 'jp-bond-session'
    if '企業物価' in title:
        return 'jp-producer-prices'
    if re.search(r'(?:米中|中国).{0,35}(?:貿易休戦|関税休戦)|(?:貿易休戦|関税休戦).{0,35}中国', title):
        return 'us-china-trade-truce'
    return None

def property_topic(title):
    return next((tag for tag, pattern in PROPERTY_PRIORITY if re.search(pattern, title)), None)

def rss_priority(category, title):
    if category == '金融市場':
        if re.search(r'quick調査|市場予想|円相場動向|寄り付き|大引け', title, re.I):
            return 0
        return 2 if re.search(r'企業物価|消費者物価|GDP|賃上げ|賃金|税制|減税|消費税|社会保障|予算|経済対策|閣議|日銀.{0,14}(?:決定|会合|政策)|衆院|参院', title, re.I) else int(rss_event(title) != 'jp-bond-session')
    if category == '世界情勢':
        return int(bool(re.search(r'首脳|関税|貿易|停戦|国際協定|IMF|FOMC|選挙|経済制裁|ECB|G20|NATO', title, re.I)))
    return int(property_topic(title) is not None)

def rss_url_key(url):
    parts = urllib.parse.urlsplit(url)
    path = parts.path.rstrip('/')
    # RSS article tokens identify the story; redirect flags are not identity.
    query = '' if parts.hostname == 'news.google.com' and path.startswith('/rss/articles/') else parts.query
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, path, query, ''))

def select_rss(category, candidates, quota, seen_ids, seen_titles, seen_urls, seen_events):
    def title_of(a):
        return normalize(headline(a['title'], a['source']))
    def rank(a):
        age = NOW - dt.datetime.fromisoformat(a['published']).replace(tzinfo=JST)
        return (age < dt.timedelta(hours=36), rss_priority(category, title_of(a)), a['published'])

    selected = []
    property_seen = set()
    for article in sorted(candidates, key=rank, reverse=True):
        title = title_of(article)
        key = re.sub(r'[\W_]+', '', title)
        event = rss_event(title)
        link = rss_url_key(article['url'])
        if article['id'] in seen_ids or key in seen_titles or link in seen_urls or (event and event in seen_events):
            continue
        if category == '不動産':
            topic = property_topic(title)
            # A second card must be recent, high-value, and not the same housing angle.
            if len(selected) >= quota and (rank(article)[0:2] != (True, 1) or topic in property_seen):
                continue
            property_seen.add(topic)
        selected.append(article)
        seen_ids.add(article['id'])
        seen_titles.add(key)
        seen_urls.add(link)
        if event:
            seen_events.add(event)
        if len(selected) >= quota + (category == '不動産'):
            break
    return selected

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
# Take three fashion cards at most. If a slot is missing, use a different qualifying
# release (footwear first) rather than a repeat or a story outside the scope.
for article in sorted(fashion, key=lambda a: fashion_lane(a) != '靴'):
    if len(new) >= 3:
        break
    release = fashion_release_key(article)
    if (not fashion_lane(article) or release in seen_fashion_releases or article['id'] in seen
            or article['url'].rstrip('/') in seen_fashion_urls):
        continue
    excerpt = article.get('_display_summary', article.get('_details', article['summary']))
    article = {key: value for key, value in article.items() if key not in ('_details', '_display_summary')}
    article_summary(article, excerpt)
    new.append(article)
    seen.add(article['id'])
    seen_fashion_urls.add(article['url'].rstrip('/'))
    if release:
        seen_fashion_releases.add(release)

seen_titles, seen_events = set(), set()
# The same publisher URL can get a new RSS headline (and hence a new ID).
seen_urls = {rss_url_key(a['url']) for a in old
             if a.get('date') != NOW.date().isoformat()
             and a.get('category') != 'ファッション' and a.get('url')}
for category, queries, domains, quota, days in LANES:
    candidates = []
    for terms in queries:
        try:
            query = f'{terms} ({domains}) when:{days}d'
            candidates.extend(a for item in feed(query) if (a := parse(item, category)))
        except Exception as exc:
            print(f'Feed error {category}/{terms}: {exc}')
    new.extend(select_rss(category, candidates, quota, seen, seen_titles, seen_urls, seen_events))

# Independently collect major events before applying the daily cap.
major = []
for terms in ['(地震 OR 津波 OR 洪水 OR 豪雨 OR 台風 OR 山火事 OR 噴火)', '(墜落 OR 列車事故 OR 爆発 OR 大規模停電 OR 侵攻 OR 空爆 OR クーデター OR 非常事態)']:
    try:
        query = f'{terms} (site:nhk.or.jp OR site:reuters.com OR site:nikkei.com OR site:kyodonews.jp OR site:bbc.com OR site:jiji.com OR site:47news.jp) when:2d'
        major.extend(a for item in feed(query) if (a := parse(item, '重大ニュース')))
    except Exception as exc:
        print(f'Major news feed error: {exc}')
priority = select_rss('重大ニュース', major, 2, seen, seen_titles, seen_urls, seen_events)
new = priority + new
while len(new) > 10:
    # Preserve at least one item in each regular category when possible.
    counts = {c: sum(a['category'] == c for a in new) for c in ('ファッション', '金融市場', '世界情勢', '不動産')}
    removable = [i for i, a in enumerate(new) if counts.get(a['category'], 0) > 1]
    if not removable:
        break
    i = max(removable, key=lambda i: (counts[new[i]['category']], i))
    new.pop(i)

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

