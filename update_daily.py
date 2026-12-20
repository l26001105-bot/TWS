#!/usr/bin/env python3
"""每日更新：抓最新交易日的資料，補進 data.js。通常 10 幾次請求、約 30～60 秒。
  1. openapi 四份（STOCK_DAY_ALL、MI_INDEX、BWIBBU_ALL、t187ap04_L）→ 換成最新版
  2. 加權、櫃買指數：重抓「本月＋上月」，依日期合併（電腦關機漏掉的日子也會補回來）
  3. 融資：最近 3 個月裡還沒有資料、或還只是初步值的交易日，補抓
任何一份抓失敗都保留舊資料，不會清空；錯誤記在 data.js 的 meta.lastRun 和 logs/update.log。
用法：python3 update_daily.py
"""
import os, sys, time
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import twslib as L

MARGIN_MONTHS = 3
LOG = os.path.join(L.HERE, "logs", "update.log")
os.makedirs(os.path.dirname(LOG), exist_ok=True)
errors, notes = [], []


def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def months_to_fetch():
    t = date.today()
    prev = (t.year - 1, 12) if t.month == 1 else (t.year, t.month - 1)
    return [prev, (t.year, t.month)]


log("===== 開始更新 =====")
D = L.load_data()
before_latest = (D.get("TAIEX") or [{}])[-1].get("date")

# 1. openapi
for key, url in L.OPENAPI.items():
    j, err = L.fetch_json(url, os.path.join(L.RAW, f"{key}.json"))
    if err or not isinstance(j, list) or not j:
        errors.append(f"{key}: {err or '沒有資料'}（保留舊資料）")
        continue
    D[key] = L.clean_openapi_rows(j)
    notes.append(f"{key} {len(j)} 筆")

# 2. 指數
for y, m in months_to_fetch():
    j, err = L.fetch_json(L.taiex_url(y, m), os.path.join(L.RAW, f"TAIEX_FMTQIK_{y}{m:02d}.json"))
    rows, perr = (None, err) if err else L.parse_taiex_month(j)
    if rows:
        D["TAIEX"] = L.merge_by_date(D.get("TAIEX"), rows)
    elif (y, m) == months_to_fetch()[-1] and date.today().day <= 7:
        notes.append(f"TAIEX {y}-{m:02d} 還沒有資料（{perr}）")
    else:
        errors.append(f"TAIEX {y}-{m:02d}: {perr}")

    j, err = L.fetch_json(L.tpex_url(y, m), os.path.join(L.RAW, f"TPEX_new_{y}{m:02d}.json"))
    rows, perr = (None, err) if err else L.parse_tpex_month(j)
    if rows:
        D["TPEX"] = L.merge_by_date(D.get("TPEX"), rows)
    elif (y, m) == months_to_fetch()[-1] and date.today().day <= 7:
        notes.append(f"TPEX {y}-{m:02d} 還沒有資料（{perr}）")
    else:
        errors.append(f"TPEX {y}-{m:02d}: {perr}")

# 2b. 開高低（K 線用）：沒有開高低的月份補抓一次，本月／上月每次都抓
need = {tuple(map(int, r["date"][:7].split("-"))) for r in D.get("TAIEX", []) if r.get("open") is None}
for y, m in sorted(need | set(months_to_fetch())):
    got = False
    for i, url in enumerate(L.taiex_ohlc_urls(y, m)):
        j, err = L.fetch_json(url, os.path.join(L.RAW, f"TAIEX_OHLC_{y}{m:02d}.json"))
        rows, perr = (None, err) if err else L.parse_taiex_ohlc(j)
        if rows:
            n, bad = L.merge_ohlc(D.get("TAIEX"), rows, f"證交所 MI_5MINS_HIST {y}-{m:02d}")
            if bad:
                errors.append(f"TAIEX 開高低 {y}-{m:02d} 收盤價和 FMTQIK 對不上，未採用：{bad}")
            got = True
            break
    if not got and (y, m) != months_to_fetch()[-1]:
        errors.append(f"TAIEX 開高低 {y}-{m:02d}: {perr}")

need = {tuple(map(int, r["date"][:7].split("-"))) for r in D.get("TPEX", []) if r.get("open") is None}
for y, m in sorted(need | set(months_to_fetch())):
    j, err = L.fetch_json(L.tpex_ohlc_url(y, m), os.path.join(L.RAW, f"TPEX_OHLC_{y}{m:02d}.json"))
    rows, perr = (None, err) if err else L.parse_tpex_ohlc_month(j)
    if rows:
        n, bad = L.merge_ohlc(D.get("TPEX"), rows, f"櫃買中心 櫃買指數(月查詢) {y}-{m:02d}")
        if bad:
            errors.append(f"TPEX 開高低 {y}-{m:02d} 收盤價和成交量值指數對不上，未採用：{bad}")
    elif (y, m) != months_to_fetch()[-1]:
        errors.append(f"TPEX 開高低 {y}-{m:02d}: {perr}")
# 備援：月查詢抓不到時，最近幾天用 OpenAPI tpex_index 補
if any(r.get("open") is None for r in D.get("TPEX", [])[-5:]):
    j, err = L.fetch_json(L.TPEX_INDEX_RECENT, os.path.join(L.RAW, "TPEX_OHLC_openapi.json"))
    rows, perr = (None, err) if err else L.parse_tpex_ohlc(j)
    if rows:
        n, bad = L.merge_ohlc(D.get("TPEX"), rows, "櫃買 OpenAPI tpex_index")
        notes.append(f"TPEX 開高低 備援補上 {n} 天")
    else:
        notes.append(f"TPEX 開高低 備援也沒抓到：{perr}")
n_ohlc = {k: sum(1 for r in D.get(k, []) if r.get("open") is not None) for k in ("TAIEX", "TPEX")}
notes.append(f"開高低 加權 {n_ohlc['TAIEX']}/{len(D.get('TAIEX', []))} 天、櫃買 {n_ohlc['TPEX']}/{len(D.get('TPEX', []))} 天")

# 3. 融資
M = D.setdefault("MARGIN", {})
for mkt, tag in (("TAIEX", "twse"), ("TPEX", "tpex_new")):
    dates = sorted(r["date"] for r in D.get(mkt, []) if r.get("date"))
    if not dates:
        continue
    last = date.fromisoformat(dates[-1])
    y, mo = last.year, last.month - MARGIN_MONTHS
    while mo <= 0:
        y, mo = y - 1, mo + 12
    cut = date(y, mo, min(last.day, 28)).isoformat()
    window = [d for d in dates if d > cut]
    store = {r["date"]: r for r in (M.get(mkt) or []) if r.get("date") in window}
    # 先用電腦裡已經有的原始檔重新解析（不連網）：補上舊格式解析失敗的日子、把初步值換成最終值
    for d in window:
        path = os.path.join(L.RAW, "margin", f"{mkt}_{tag}_{d.replace('-', '')}.json")
        if os.path.exists(path):
            j, err = L.read_json(path)
            parsed, info = (None, err) if err else L.parse_margin(j)
            if parsed:
                L.apply_margin(store, window, d, parsed, f"{os.path.basename(path)}：{info}")
    # 要抓的日子：還沒資料的；以及「還只是初步值」那天的下一個交易日（抓它才拿得到最終值）
    todo = set()
    for i, d in enumerate(window):
        if d not in store:
            todo.add(d)
        elif not store[d].get("final") and i + 1 < len(window):
            todo.add(window[i + 1])
    todo = sorted(set(todo))
    if len(todo) > 70:
        notes.append(f"{mkt} 融資有 {len(todo)} 天要補，這次先補最近 70 天，其餘下次再補")
        todo = todo[-70:]
    for d in todo:
        path = os.path.join(L.RAW, "margin", f"{mkt}_{tag}_{d.replace('-', '')}.json")
        j, err = L.fetch_json(L.margin_url(mkt, d), path)
        parsed, info = (None, err) if err else L.parse_margin(j)
        if parsed is None:
            if d == window[-1]:
                notes.append(f"{mkt} {d} 融資還沒公布或抓不到（{info}），下次再補")
            else:
                errors.append(f"{mkt} 融資 {d}: {info}")
            continue
        L.apply_margin(store, window, d, parsed, f"{os.path.basename(path)}：{info}")
    M[mkt] = [store[d] for d in window if d in store]
M.pop("errors", None)
M["sources"] = {"TAIEX": "證交所 信用交易統計 MI_MARGN（selectType=MS）融資金額",
                "TPEX": "櫃買中心 上櫃股票融資融券餘額 合計列 融資金"}

after_latest = (D.get("TAIEX") or [{}])[-1].get("date")
D.setdefault("meta", {})
D["meta"]["updatedAt"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
D["meta"]["lastRun"] = {"at": D["meta"]["updatedAt"], "errors": errors, "notes": notes}
L.save_data(D)

for n in notes:
    log("  " + n)
for e in errors:
    log("  錯誤：" + e)
log(f"完成。最新交易日 {before_latest} → {after_latest}；"
    f"融資 上市 {len(M.get('TAIEX', []))} 天、上櫃 {len(M.get('TPEX', []))} 天；錯誤 {len(errors)} 筆")
