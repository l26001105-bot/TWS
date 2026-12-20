"""TWS 共用函式：抓檔、數字解析、data.js 讀寫、各報表解析。
所有數字都從抓到的原始檔解析；解析不了就回 None，絕不自己填。"""
import hashlib, json, os, ssl, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_JS = os.path.join(HERE, "data.js")
RAW = os.path.join(HERE, "raw")
UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
CTX = ssl.create_default_context()
PAUSE = 3  # 每次請求間隔秒數


def fetch_json(url, path):
    """抓 url，原始內容存到 path，回傳 (JSON 或 None, 錯誤或 None)。"""
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=30, context=CTX) as r:
            body = r.read()
    except Exception as e:
        return None, f"連線失敗：{e}"
    finally:
        time.sleep(PAUSE)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(body)
    return read_json(path)


def read_json(path):
    try:
        return json.loads(open(path, "rb").read().decode("utf-8-sig")), None
    except Exception as e:
        return None, f"不是 JSON：{e}"


def num(s):
    """'1,234.56' -> 1234.56；空白、'--'、'X0.00' 等回 None。"""
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return s
    t = str(s).replace(",", "").strip()
    if t.startswith("+"):
        t = t[1:]
    try:
        v = float(t)
        return int(v) if v.is_integer() and "." not in t else v
    except ValueError:
        return None


def roc_to_iso(s):
    try:
        y, m, d = str(s).strip().split("/")
        return f"{int(y) + 1911:04d}-{int(m):02d}-{int(d):02d}"
    except Exception:
        return None


def pick(fields, *words, exact=None):
    for i, f in enumerate(fields):
        f = str(f)
        if exact is not None and f == exact:
            return i
        if exact is None and all(w in f for w in words):
            return i
    return None


# ---------- data.js ----------
def load_data():
    s = open(DATA_JS, encoding="utf-8").read()
    return json.loads(s[s.index("=") + 1:].rstrip().rstrip(";"))


def save_data(d):
    """先寫暫存檔再換名，頁面不會讀到寫一半的檔案。"""
    body = {k: v for k, v in d.items() if k != "meta"}
    d.setdefault("meta", {})["version"] = hashlib.sha1(
        json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:12]
    tmp = DATA_JS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("window.DATA = ")
        json.dump(d, f, ensure_ascii=False, indent=1)
        f.write(";\n")
    os.replace(tmp, DATA_JS)


# ---------- openapi ----------
OPENAPI = {
    "STOCK_DAY_ALL": "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL",
    "MI_INDEX":      "https://openapi.twse.com.tw/v1/exchangeReport/MI_INDEX",
    "BWIBBU_ALL":    "https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL",
    "t187ap04_L":    "https://openapi.twse.com.tw/v1/opendata/t187ap04_L",
}
TEXT_KEYS = {"Date", "Code", "Name", "公司代號", "公司名稱", "出表日期", "發言日期", "發言時間",
             "主旨", "符合條款", "事實發生日", "說明", "指數", "漲跌", "股利年度", "財報年/季"}


def clean_openapi_rows(j):
    rows = []
    for r in j:
        out = {}
        for k, v in r.items():
            if v in ("", "--", None):
                out[k] = None
            elif k.strip() in TEXT_KEYS or num(v) is None:
                out[k] = v
            else:
                out[k] = num(v)
        rows.append(out)
    return rows


# ---------- 指數（月資料）----------
def taiex_url(y, m):
    return f"https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK?date={y}{m:02d}01&response=json"


def parse_taiex_month(j):
    if not j or j.get("stat") != "OK":
        return None, f"stat={(j or {}).get('stat')}"
    f = j.get("fields", [])
    iD, iC, iV, iA = pick(f, "日期"), pick(f, "指數"), pick(f, "成交股數"), pick(f, "成交金額")
    if None in (iD, iC):
        return None, f"欄位對不上：{f}"
    rows = []
    for r in j.get("data", []):
        rows.append({"date": roc_to_iso(r[iD]), "close": num(r[iC]),
                     "volumeShares": num(r[iV]) if iV is not None else None,
                     "turnover": num(r[iA]) if iA is not None else None})
    return [r for r in rows if r["date"]], None


def tpex_url(y, m):
    return f"https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingIndex?date={y}/{m:02d}/01&response=json"


def parse_tpex_month(j):
    tables = (j or {}).get("tables") or []
    if not tables or not tables[0].get("data"):
        return None, "沒有資料"
    t = tables[0]
    f, data = t.get("fields", []), t["data"]
    iD = pick(f, "日期")
    iC = pick(f, "櫃買指數") if pick(f, "櫃買指數") is not None else pick(f, "指數")
    iV = pick(f, "成交張數") if pick(f, "成交張數") is not None else pick(f, "成交股數")
    iA = pick(f, "金額")
    if None in (iD, iC):
        return None, f"欄位對不上：{f}"
    rows = []
    for r in data:
        rows.append({"date": roc_to_iso(r[iD]), "close": num(r[iC]),
                     "volume": num(r[iV]) if iV is not None else None,
                     "volumeUnit": f[iV] if iV is not None else None,
                     "turnover": num(r[iA]) if iA is not None else None,
                     "turnoverUnit": f[iA] if iA is not None else None})
    return [r for r in rows if r["date"]], None


def merge_by_date(old, new):
    m = {r["date"]: r for r in old or []}
    for r in new:
        m[r["date"]] = r
    return [m[k] for k in sorted(m)]


# ---------- 融資 ----------
def margin_url(mkt, iso):
    if mkt == "TAIEX":
        return f"https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?date={iso.replace('-', '')}&selectType=MS&response=json"
    return f"https://www.tpex.org.tw/www/zh-tw/margin/balance?date={iso.replace('-', '/')}&response=json"


def _unit(label):
    if "仟元" in label or "千元" in label:
        return 1000
    if "元" in label:
        return 1
    return None


def parse_margin(j):
    """回傳 ({'today': 元, 'prev': 元}, 說明) 或 (None, 錯誤)。
    上市：tables[].data 裡「融資金額(仟元)」列，欄位「今日餘額」「前日餘額」。
    上櫃：tables[].summary 裡「融資金(仟元)」列，欄位「資餘額」「前資餘額(張)」位置。"""
    for t in (j or {}).get("tables") or []:
        if not isinstance(t, dict):
            continue
        f = [str(x) for x in t.get("fields", [])]
        rows = (t.get("data") or []) + (t.get("summary") or [])
        for r in rows:
            if not isinstance(r, list):
                continue
            label = next((str(c) for c in r[:2] if "融資金" in str(c)), None)
            if not label:
                continue
            fac = _unit(label)
            if fac is None:
                return None, f"看不出單位：{label}"
            iT = pick(f, "今日餘額")
            if iT is None:
                iT = pick(f, exact="資餘額")
            iP = pick(f, "前日餘額")
            if iP is None:
                iP = pick(f, "前資餘額")
            if iT is None or iT >= len(r):
                return None, f"找到「{label}」但找不到今日餘額欄：{f}"
            today = num(r[iT])
            prev = num(r[iP]) if iP is not None and iP < len(r) else None
            if today is None:
                return None, f"今日餘額不是數字：{r[iT]!r}"
            return {"today": today * fac, "prev": prev * fac if prev is not None else None}, \
                f"{label}／{f[iT]}"
    return None, "回應裡找不到融資金額合計列"


def apply_margin(store, dates, iso, parsed, src):
    """把某天的解析結果寫進 store（{date: {...}}）。
    今日餘額 → 當天（初步值，final=False，除非已有最終值）
    前日餘額 → 前一個交易日（最終值，final=True）"""
    cur = store.get(iso)
    if not (cur and cur.get("final")):
        store[iso] = {"date": iso, "balance": parsed["today"], "final": False, "source": src}
    i = dates.index(iso) if iso in dates else -1
    if parsed.get("prev") is not None and i > 0:
        p = dates[i - 1]
        store[p] = {"date": p, "balance": parsed["prev"], "final": True, "source": src + "（隔日報表的前日餘額）"}
