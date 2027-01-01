import json
import re
import requests
import pyodbc
import webbrowser
import time
import urllib
from collections import Counter
from datetime import datetime
from bs4 import BeautifulSoup
from slugify import slugify
from configparser import ConfigParser

config = ConfigParser()
config.read('config.ini')
conn_str = config['DEFAULT']['CW']
conn = pyodbc.connect(conn_str)


def insert_by_titles():
    en_titles = []
    with open('./titles.tsv', 'r', encoding='utf8') as f:
        for l in f:
            en_titles.append(l.split('\t')[2].strip())
    for title in en_titles:
        title = urllib.parse.quote_plus(title.replace(' ', '_'))
        url = f'https://en.wikipedia.org/w/index.php?title={title}&redirect=no'
        insert_en_title(url)
        print()

def insert_en_title(titleurl, depth=1):
    """
    Recursively insert wikidata item by given wikipedia article title and its hypernyms (3 levels up)
    """
    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0 Safari/537.36"
    }
    r = requests.get(titleurl, headers=headers)
    soup = BeautifulSoup(r.content, features='html5lib')
    # print(soup.text)
    link_wikidata = soup.select_one('li#t-wikibase')
    if link_wikidata is None:
        print('No wikidata -', titleurl)
        return
    wikidata_id = re.search(r'\d+$', link_wikidata.find_all('a')[0]['href']).group(0)
    en_title = soup.select_one('h1#firstHeading').text
    langs = {'en': re.sub(r"\'", "''", en_title)}
    for a_tag in soup.find_all('a', class_='interlanguage-link-target', href=True):
        lang_code = re.match(r'https:\/\/([a-z\-]+)', a_tag['href'])[1]
        wiki_title = re.sub(r' – [^–]+$', '', a_tag['title'])
        wiki_title = re.sub(r"\'", "''", wiki_title)
        langs[lang_code] = wiki_title
    text_lastedit = re.search(r'on (\d{1,2} \w+ \d{4})', soup.select_one('li#footer-info-lastmod').text).group(1)
    date_lastedit = datetime.strptime(text_lastedit, '%d %B %Y').strftime('%Y-%m-%d')
    print(('Q'+wikidata_id).ljust(12, ' '), date_lastedit, len(langs), en_title, sep='\t')

    if len(langs) >= 4 and not en_title.startswith('Category:') and not en_title.startswith('Wikipedia:'):
        sql_insert_wiki(wikidata_id, langs, date_lastedit, depth)
        if depth <= 2:
            depth += 1
            sparql_get_hyperclass(wikidata_id, depth)

def sql_insert_wiki(wikidata_id: int, langs: dict, date_lastedit: str, depth: int = 1):
    """
    Insert or update a Wikidata item and its multilingual Wikipedia titles in the SQL DB.
    - wikidata_id: int (numeric, no 'Q')
    - langs: dict of {lang_code: title}
    - date_lastedit: str in format 'YYYY-MM-DD'
    - depth: recursion depth
    """
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, lang_count, edited_enwiki FROM wiki.item WHERE id = ?",
        (wikidata_id,)
    )
    rs = cursor.fetchall()
    if len(rs) == 0:
        # Insert new item
        cursor.execute(
            """
            INSERT INTO wiki.item (id, lang_count, hypernym, created, updated, edited_enwiki)
            VALUES (?, ?, NULL, GETDATE(), GETDATE(), ?)
            """,
            (wikidata_id, len(langs), date_lastedit)
        )
        conn.commit()
        cursor.execute(prepare_insert_articles(wikidata_id, langs))
        conn.commit()
        print(('Q' + str(wikidata_id)).ljust(12), "Created")
        if depth > 1:
            with open('./sortitles.tsv', 'a', encoding='utf8') as f:
                f.write(
                    ('Q' + str(wikidata_id)).ljust(12) + " Created\t" +
                    "https://en.wikipedia.org/wiki/" +
                    langs['en'].replace(' ', '_').replace("''", "'") +
                    "\n"
                )
    elif rs[0][1] != len(langs) or str(rs[0][2])[:7] != date_lastedit[:7]:
        # Update item if language count or month of last edit changed
        cursor.execute(
            """
            UPDATE wiki.item
            SET lang_count=?, edited_enwiki=?, updated=GETDATE()
            WHERE id=?
            """,
            (len(langs), date_lastedit, wikidata_id)
        )
        conn.commit()
        cursor.execute("DELETE FROM wiki.article WHERE item = ?", (wikidata_id,))
        conn.commit()
        cursor.execute(prepare_insert_articles(wikidata_id, langs))
        conn.commit()
        print(('Q' + str(wikidata_id)).ljust(12), "Updated")

def prepare_insert_articles(wikidata_id, langs):
    values = []
    for c,t in langs.items():
        s = slugify(t, separator='', lowercase=False)
        values.append(f"( {wikidata_id}, '{c}', N'{t}', '{s}', SOUNDEX('{s}'),SOUNDEX(REVERSE('{s}')) )")
    return f"INSERT INTO wiki.article (item, language, title, title_latin, soundexo, soundexr) VALUES {', '.join(values)}"

def sql_add_language_coord():
    LexiMap = hypernyms = json.load(open('./lexical_map.json','r'))
    cursor = conn.cursor()
    for lexi in LexiMap:
        sqlstr = f"UPDATE wiki.language SET coord_x={lexi['x']}, coord_y={lexi['y']} WHERE code='{lexi['l']}'"
        print(sqlstr)
        cursor.execute(sqlstr)
    conn.commit()

def sql_find_language_fix():
    cursor = conn.cursor()
    cursor.execute("SELECT code FROM wiki.language ORDER BY rank")
    for row in cursor.fetchall():
        sqlstr = f"""SELECT code, a.title FROM wiki.language l
        CROSS APPLY (
            SELECT item,title FROM wiki.article a
            WHERE a.item = l.item 
            AND a.language = '{row[0]}'
        ) a
        ORDER BY a.title"""
        cursor.execute(sqlstr)
        words = []
        for r in cursor.fetchall():
            words.extend([x for x in re.split(r'\W+', r[1]) if x])
        for c in Counter(words).most_common(1):
            if c[1] > 30 and len(c[0])>3:
                sqlstr = f"UPDATE wiki.language SET langfix=N'{c[0]}' WHERE code='{row[0]}'"
                print(sqlstr)
                cursor.execute(sqlstr)
                conn.commit()

def sql_update_language_articles():
    cursor = conn.cursor()
    with open('./titlearticles.tsv', 'r', encoding='utf8') as f:
        for l in f:
            s = l.split('\t')
            a = int(s[4].replace(',',''))
            sqlstr = f"UPDATE wiki.language SET articles={a} WHERE code='{s[3]}'"
            cursor.execute(sqlstr)
    conn.commit()

def sql_update_category_hexgram():
    hexgram = '䷀䷁䷂䷃䷄䷅䷆䷇䷈䷉䷊䷋䷌䷍䷎䷏䷐䷑䷒䷓䷔䷕䷖䷗䷘䷙䷚䷛䷜䷝䷞䷟䷠䷡䷢䷣䷤䷥䷦䷧䷨䷩䷪䷫䷬䷭䷮䷯䷰䷱䷲䷳䷴䷵䷶䷷䷸䷹䷺䷻䷼䷽䷾䷿'
    cursor = conn.cursor()
    for i,h in enumerate(hexgram, start=1):
        sqlstr = f"UPDATE wiki.category SET hexgram=N'{h}' WHERE place='{i}'"
        cursor.execute(sqlstr)
    conn.commit()


def sparql_get_hyperclass(qid: int, depth: int = 0):
    """
    Fetch 'instance of' (P31) and 'subclass of' (P279) relations for a Wikidata item,
    and recursively insert their English Wikipedia articles.
    - qid: numeric Wikidata ID (e.g. 42, not 'Q42')
    - depth: recursion depth
    """
    sparql = f"""
    SELECT * WHERE {{
      {{
        SELECT ?c ?cLabel ?article {{
          VALUES (?i) {{ (wd:Q{qid}) }}
          ?i wdt:P31 ?c .
          ?article schema:about ?c ;
                   schema:inLanguage "en" ;
                   schema:isPartOf <https://en.wikipedia.org/> .
          SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
        }}
      }}
      UNION
      {{
        SELECT ?s ?sLabel ?article {{
          VALUES (?i) {{ (wd:Q{qid}) }}
          ?i wdt:P279 ?s .
          ?article schema:about ?s ;
                   schema:inLanguage "en" ;
                   schema:isPartOf <https://en.wikipedia.org/> .
          SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
        }}
      }}
    }}
    """
    headers = {
        "Accept": "application/json",
        "User-Agent": "MyWikidataBot/0.1 (your_email@example.com)"  # polite UA
    }
    try:
        r = requests.get(
            "https://query.wikidata.org/sparql",
            headers=headers,
            params={"query": sparql}
        )
        r.raise_for_status()
        res = r.json()
    except Exception as e:
        print(f"Q{qid} SPARQL error:", e)
        return

    for b in res.get("results", {}).get("bindings", []):
        if "c" in b:
            qid_target = int(b["c"]["value"].rsplit("/", 1)[-1].replace("Q", ""))
            if qid_target != qid:
                instance_of = b["cLabel"]["value"]
                print(f"Q{qid}", "is", "instance_of", instance_of, sep="\t")
                insert_en_title(b["article"]["value"], depth + 1)
        if "s" in b:
            qid_target = int(b["s"]["value"].rsplit("/", 1)[-1].replace("Q", ""))
            if qid_target != qid:
                subclass_of = b["sLabel"]["value"]
                print(f"Q{qid}", "is", "subclass_of", subclass_of, sep="\t")
                insert_en_title(b["article"]["value"], depth + 1)

    print("Depth:", depth)


def sparql_batch_hypernym_update(hypernym, hid, is_instance=True, n_subclass=None):
    """
    1. Query wikidata, select all hyponymes of the hypernym (hid), by given is_instance, n_subclass criteria, as `items_all`
    2. Per every 2000 items batch, update wiki.item.hypernym. Items in wikidata are not necessarily in already in db
    """
    path = ''
    if is_instance:
        path += 'wdt:P31?/'
    if n_subclass is None:
        path += 'wdt:P279*'
    else:
        path += '/'.join(['wdt:P279?'] * n_subclass)
    path = path.rstrip('/')
    all_items = []
    offset = 0
    retry_limit = 10
    batch_size = 2500
    while True:
        sparql = f"""
SELECT DISTINCT ?item WHERE {{
    VALUES ?hypernym {{ wd:Q{hid} }}
    ?item {path} ?hypernym;
        wikibase:sitelinks ?linkCount.
    FILTER (?linkCount >= 20)
}} LIMIT {batch_size} OFFSET {offset}
"""
        for attempt in range(0, retry_limit):
            try:
                headers = {"Accept": "application/json", "User-Agent": "MyBot/0.1"}
                r = requests.get(
                    "https://query.wikidata.org/sparql",
                    headers=headers,
                    params={"query": sparql},
                    timeout=600
                )
                r.raise_for_status()
                res = r.json(strict=False)
                break
            except Exception as e:
                print(f"Retry {attempt+1}/{retry_limit} for OFFSET {offset}: {e}")
                time.sleep(attempt * 1)
        else:
            raise RuntimeError(f"Failed to fetch batch with OFFSET {offset} after {retry_limit} retries")
        items_batch = [
            int(b["item"]["value"].rsplit("/", 1)[-1].replace("Q", ""))
            for b in res.get("results", {}).get("bindings", [])
        ]
        all_items.extend(items_batch)
        print(f"Fetched {len(items_batch)} items (total so far: {len(all_items)})")
        if not items_batch or len(items_batch) < batch_size:
            break  # No more results
        offset += batch_size

    items_all = [str(qid) for qid in all_items]
    for i in range(0,1000000,2000):
        items = items_all[i:i+2000]
        if len(items) == 0:
            break
        sqlstr = f"UPDATE wiki.item SET hypernym = {hypernym} WHERE id IN ({','.join(items)[:-1]})"
        cursor = conn.cursor()
        cursor.execute(sqlstr)
        conn.commit()
        sqlstr = f"SELECT id FROM wiki.item WHERE id IN ({','.join([str(i) for i in items])[:-1]})"
        cursor.execute(sqlstr)
        rs = [r[0] for r in cursor.fetchall()]
        print(f'{len(rs)} of {len(items)} items hypernym updated as {hypernym} ({hid})')
    return len(rs)

def build_hypernym_grid(hypernym=None):
    hypernyms = json.load(open('./hypernyms.json', 'r', encoding='utf-8'))
    t0 = datetime.now()
    for h in hypernyms:
        hlabel, hitem = h['hypernym'], h['queries'][0]['item']
        for q in h['queries']:
            print(hlabel, hitem, q.values())
            res, retry = None, 0
            while res is None and retry < 20:
                try:
                    res = sparql_batch_hypernym_update(
                        hitem,
                        q['item'],
                        q['or_instance'],
                        q['subclass_deep']
                    )
                except Exception as e:
                    retry += 1
                    print('Retry', retry, str(e))

        t1 = datetime.now()
        print(t1 - t0)


def order_hyperitemss():
    hitems = {}
    with open('./sortitems.tsv', 'r', encoding='utf8') as f:
        for l in f:
            l = l.strip()
            if l:
                hypernym, hid, id, lc = l.split('\t')
                hitems[id] = (hypernym, hid, int(lc))
    with open('./sortitems1.tsv', 'w', encoding='utf8') as f:
        for k,v in sorted(hitems.items(), key=lambda i: (i[1][2],i[1][0],i[1][1],i[0]), reverse=True):
            f.write(f'{v[0]}\t{v[1]}\t{v[2]}\t{k}\n')

def open_sparql_item_links():
    with open('./sortitems1.tsv', 'r', encoding='utf8') as f:
        for l in f:
            qid=l.split('\t')[3]
            sparql="""SELECT DISTINCT ?item ?article
    WHERE {
    VALUES ?item { wd:Q"""+str(qid)+""" } 
    ?item  wikibase:sitelinks ?linkCount.
    ?article schema:about ?item .
    ?article schema:inLanguage "en" .
    ?article schema:isPartOf <https://en.wikipedia.org/> .
    SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
    FILTER (?linkCount >= 20)
    }"""
            headers = {'Accept':'application/json'}
            r = requests.get('https://query.wikidata.org/sparql?query='+sparql, headers=headers)
            res,retry = None,0
            while res is None and retry < 5:
                try:
                    res = r.json()
                    for b in res['results']['bindings']:
                        link = b['article']['value']
                        webbrowser.open(link, new=0, autoraise=True)
                        print(qid, link, sep='\t')
                except Exception as e:
                    retry+=1
                    print('Retry',retry,qid,str(e),sep='\t')
            time.sleep(0.8)


def delete_by_en_title(en_title):
    sqlq = f"SELECT item FROM wiki.article WHERE language='en' AND title=N'{en_title}'"
    cursor = conn.cursor()
    res = []
    for row in cursor.execute(sqlq):
        res.append(row)
    if len(res) == 0:
        print('Cannot find:', en_title)
        return
    item = res[0][0]
    sqld = f"DELETE FROM wiki.article WHERE item = {item}"
    cursor.execute(sqld)
    conn.commit()
    sqld = f"DELETE FROM wiki.item WHERE id = {item}"
    cursor.execute(sqld)
    conn.commit()
    print('deleted', item, en_title)

def delete_by_wikidata_id(item):
    cursor = conn.cursor()
    sqld = f"DELETE FROM wiki.article WHERE item = {item}"
    cursor.execute(sqld)
    conn.commit()
    sqld = f"DELETE FROM wiki.item WHERE id = {item}"
    cursor.execute(sqld)
    conn.commit()
    print('deleted', item)


tbdws = [
'Deaths in 2024',
'',
'Administrative divisions of Georgia (country)',
'Algerian Desert',
'Aphaia',
'Arcadia Conference',
'Audi e-tron (brand)',
'Aukštaitija',
'Auteuil, Paris',
'Awa Province (Tokushima)',
'Azad Kashmir',
'Baccio Bandinelli',
'Bayan I',
'Beorn',
'Catilinarian orations',
'Cephisodotus the Elder',
'Censorship in Turkey',
'Cichlid',
'Cinema of Japan',
'Cniva',
'Coop Himmelb(l)au',
'CoronaVac',
'Ctesias',
'Dattatreya',
'Detention of Mark Bernstein',
'Dicuil',
'Ephialtes',
'Erie Canal',
'Erishum II',
'Etxalar',
'Eucestoda',
'F',
'Fan Li',
'Faustus of Byzantium',
'Finland',
'Flavon',
'French euro coins',
'Gan Ying',
'Gondolin',
'Haggai',
'Henutsen',
'Hezron',
'Hiram Abiff',
'History of County Wexford',
'Hyaluronidase',
'Ictinus',
'Italy',
'Irish Singles Chart',
'Ivano-Fracena',
'Las Regueras',
'Lardaro',
'Le Petit Nicolas',
'Los caprichos',
'Louis de Beaufront',
'Luis Corvalán',
'Madonna of Chancellor Rolin',
'Makurdi',
'Mazda 121',
'Milarepa',
'Mkhare',
'Museums of Mequinenza',
'Mutnofret',
'National anthem of Afghanistan',
'National anthems of Afghanistan',
'One Day International',
'Otto Wilhelm von Struve',
'Peaky Blinders',
'Peire Vidal',
'Pesniary',
'Peter and the Wolf',
'Pierre Brassau',
'Pope Joan',
'Pleyel et Cie',
'Puta, Azerbaijan',
'QRIO',
'Ramtek',
'Reed Creek, Georgia',
'Robonaut',
'RTS,S',
'São Tomé and Príncipe',
'Sault Ste. Marie',
"Say''s Political Economy",
'Spesmilo',
'Terpander',
'Tehuacán',
'Tezuka Osamu Cultural Prize',
'The Architectural Work of Le Corbusier',
'The Rape of Lucrece',
'Tiridates III of Parthia',
'Titus Tatius',
'Tonga Trench',
'Train categories in Europe',
'Transport in Albania',
'Túrin Turambar',
'Ultratop',
'UnionPay',
'Usedom',
'Yemen',
'Yuan Zhen',
'Zacchaeus',
'Zadok',
'1980s',
'List of academic ranks',
'List of algorithms',
'List of animal sounds',
'List of ball games',
'List of best-selling comic series',
'List of bones of the human skeleton',
'List of characters in Ramayana',
'List of chess players',
'List of chess variants',
'List of countries and dependencies by area',
'List of culinary fruits',
'List of designated terrorist groups',
'List of effects',
'List of elevators of the human body',
'List of environmental organizations',
'List of federally recognized tribes in the contiguous United States',
'List of federally recognized tribes in the United States',
'List of hepato-biliary diseases',
'List of infectious diseases',
'List of Latin phrases',
'List of legal entity types by country',
'List of literary movements',
'List of named alloys',
'List of national mottos',
'List of Pakistani breads',
'List of particles',
'List of pasta',
'List of philosophical problems',
'List of philosophies',
'List of rock formations',
'List of seas',
'List of schools of philosophy',
'List of space facilities',
'List of tectonic plates',
'List of the Pre-Roman peoples of the Iberian Peninsula',
'List of track gauges',
'List of trigonometric identities',
'List of water sports',
'List of Wikipedia controversies',
'Bodies of the European Union and the Euratom',
]

for c in tbdws:
    delete_by_en_title(c)
    

if __name__ == '__main__':
    insert_by_titles()
    # build_hypernym_grid()
    # open_sparql_item_links()
    # sparql_batch_hypernym_update(514,66394244)
    # sql_add_language_coord()
    # sql_update_language_articles()
    # delete_by_wikidata_id(244339)
    conn.close()
