# -*- coding: utf-8 -*-
"""跨资产资金流看板：纯接口取数 + 模板化解读生成 data.json。
零第三方依赖，仅用 curl + 标准库。新浪口径：正=流入/上涨(红)，负=流出/下跌(绿)。
运行在 GitHub Actions（UTC runner），所有对外日期用北京时间。
"""
import json, os, subprocess, time, datetime

BASE = os.path.dirname(os.path.abspath(__file__))
CN_TZ = datetime.timezone(datetime.timedelta(hours=8))
NOW = datetime.datetime.now(CN_TZ)
TODAY = NOW.strftime('%Y-%m-%d')
WEEK = ['周一','周二','周三','周四','周五','周六','周日'][NOW.weekday()]

def curl(url, timeout=25, referer='https://finance.sina.com.cn'):
    cmd = ['curl', '-s', '--noproxy', '*', '--max-time', str(timeout),
           '-H', 'Referer: ' + referer, '-A', 'Mozilla/5.0', url]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore')
        return r.stdout or ''
    except Exception:
        return ''

# ---------------- 新浪行情解析 ----------------
def sina(codes, retries=2):
    """返回 {code: [fields]}；对空响应重试（云端接口偶发空体）。"""
    url = 'https://hq.sinajs.cn/list=' + ','.join(codes)
    for attempt in range(retries + 1):
        txt = curl(url)
        out = {}
        for line in txt.strip().split('\n'):
            if '="' not in line:
                continue
            k = line.split('=', 1)[0].replace('var hq_str_', '').strip()
            v = line.split('"')[1] if '"' in line else ''
            if v:
                out[k] = v.split(',')
        if out:
            return out
        if attempt < retries:
            time.sleep(1.0 * (attempt + 1))
    return {}

def fnum(x):
    try:
        return float(x)
    except Exception:
        return None

def pct(new, old):
    if new is None or old in (None, 0):
        return None
    return round((new / old - 1) * 100, 2)

# ---------------- 各板块取数 ----------------
# 宽基指数：s_ 返回 [名称, 当前点位, 涨跌额, 涨跌幅%, 成交量, 成交额]
INDEX_CODES = [
    ('s_sh000001','上证指数'), ('s_sz399001','深证成指'), ('s_sz399006','创业板指'),
    ('s_sh000688','科创50'), ('s_sh000300','沪深300'), ('s_sh000016','上证50'),
    ('s_sh000905','中证500'), ('s_sh000852','中证1000'), ('s_bj899050','北证50'),
]
# 商品：nf_ 连续合约。大商所/上期所格式字段[3]最新价? 统一用「收盘 vs 昨结」的另一路径：
# 实测 nf_AU0 格式: [0]名 [2]开 [3]高 [4]低 [5]收 [6]昨收? ; nf_TL0 格式不同(前几个是价)。
# 稳健做法：用日K接口拿昨收，快快照拿现价。这里改用与技术分析看板相同的日K接口取涨跌幅，最可靠。
DAILY_URL = ('https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var%20_s=/'
             'InnerFuturesNewService.getDailyKLine?symbol={s}')

def daily_change(symbol):
    """用日K接口取最新一根 vs 上一根的涨跌幅(%)，稳。返回 (chg, last_date)。"""
    txt = ''
    for _ in range(3):
        txt = curl(DAILY_URL.format(s=symbol))
        if '[' in txt and ']' in txt:
            break
        time.sleep(0.8)
    if '[' not in txt or ']' not in txt:
        return None, None
    try:
        arr = json.loads(txt[txt.index('['):txt.rindex(']') + 1])
        if len(arr) < 2:
            return None, None
        c1 = fnum(arr[-1].get('c')); c0 = fnum(arr[-2].get('c'))
        return pct(c1, c0), arr[-1].get('d')
    except Exception:
        return None, None

def daily_series_changes(symbol, n=25):
    txt = curl(DAILY_URL.format(s=symbol))
    if '[' not in txt or ']' not in txt:
        return None
    try:
        arr = json.loads(txt[txt.index('['):txt.rindex(']') + 1])
        return arr[-n:]
    except Exception:
        return None

# 商品分组（用技术分析看板已验证的连续合约代码）
COMMODITY_GROUPS = {
    '贵金属': ['AU0','AG0'],
    '有色金属': ['CU0','AL0','ZN0','PB0','NI0','SN0'],
    '黑色系': ['RB0','HC0','I0','JM0','J0'],
    '能源化工': ['SC0','FU0','BU0','TA0','MA0','EG0','PP0','L0','V0'],
    '农产品': ['M0','Y0','P0','OI0','RM0','A0','B0','C0','JD0','LH0'],
    '新能源金属': ['LC0','SI0','PS0'],
    '软商品': ['SR0','CF0','AP0','CJ0'],
    '航运橡胶': ['EC0','RU0','NR0'],
}
COMMODITY_NAME = {
    'AU0':'黄金','AG0':'白银','CU0':'铜','AL0':'铝','ZN0':'锌','PB0':'铅','NI0':'镍','SN0':'锡',
    'RB0':'螺纹钢','HC0':'热卷','I0':'铁矿石','JM0':'焦煤','J0':'焦炭',
    'SC0':'原油','FU0':'燃油','BU0':'沥青','TA0':'PTA','MA0':'甲醇','EG0':'乙二醇',
    'PP0':'聚丙烯','L0':'塑料','V0':'PVC',
    'M0':'豆粕','Y0':'豆油','P0':'棕榈油','OI0':'菜油','RM0':'菜粕','A0':'豆一','B0':'豆二',
    'C0':'玉米','JD0':'鸡蛋','LH0':'生猪',
    'LC0':'碳酸锂','SI0':'工业硅','PS0':'多晶硅',
    'SR0':'白糖','CF0':'棉花','AP0':'苹果','CJ0':'红枣',
    'EC0':'集运指数','RU0':'橡胶','NR0':'20号胶',
}
BOND_CODES = [('TL0','30年期国债'),('T0','10年期国债'),('TF0','5年期国债'),('TS0','2年期国债')]
FX_CODES = [
    ('fx_seurusd','欧元/美元'),('fx_sgbpusd','英镑/美元'),('fx_saudusd','澳元/美元'),
    ('fx_susdjpy','美元/日元'),('fx_susdchf','美元/瑞郎'),('fx_susdcnh','美元/离岸人民币'),
]
CRYPTO = ['BTC_USDT','ETH_USDT','SOL_USDT','XRP_USDT','BNB_USDT','DOGE_USDT','ADA_USDT','AVAX_USDT']
CRYPTO_NAME = {'BTC_USDT':'比特币','ETH_USDT':'以太坊','SOL_USDT':'Solana','XRP_USDT':'瑞波币',
               'BNB_USDT':'币安币','DOGE_USDT':'狗狗币','ADA_USDT':'艾达币','AVAX_USDT':'雪崩'}

# ---------------- 生成辅助 ----------------
def strength_from(changes):
    """根据一组涨跌幅算资金强度(0-100)与方向：涨多=流入红，跌多=流出绿。"""
    vals = [v for v in changes if v is not None]
    if not vals:
        return 50, 'neutral', '中性', 50, '数据不足'
    up = sum(1 for v in vals if v > 0.05)
    down = sum(1 for v in vals if v < -0.05)
    avg = sum(vals) / len(vals)
    ratio = up / len(vals)
    strength = int(max(5, min(95, 50 + avg * 6 + (ratio - 0.5) * 40)))
    if avg > 0.15 or ratio > 0.6:
        direction, dc = 'long', '流入'
    elif avg < -0.15 or ratio < 0.4:
        direction, dc = 'short', '流出'
    else:
        direction, dc = 'neutral', '中性'
    sc = '偏强' if strength >= 65 else ('偏弱' if strength <= 40 else '均衡')
    return strength, direction, dc, strength, sc

def note_for(name, chg):
    if chg is None:
        return f'{name}：暂无数据'
    return f'{name}：{"涨" if chg>=0 else "跌"}{abs(chg):.2f}%（收盘口径）'

def load_prev(path):
    try:
        d = json.load(open(path, encoding='utf-8'))
        return {k: {'strength': v.get('strength'), 'direction': v.get('direction')}
                for k, v in d.get('categories', {}).items()}
    except Exception:
        return {}

# ---------------- 主流程 ----------------
def main():
    print(f'生成跨资产看板数据：{TODAY} {WEEK}', flush=True)

    # 1) 宽基指数
    idx_raw = sina([c for c, _ in INDEX_CODES])
    indexes = []
    idx_changes = []
    for code, name in INDEX_CODES:
        arr = idx_raw.get(code)
        chg = fnum(arr[3]) if arr and len(arr) > 3 else None
        idx_changes.append(chg)
        indexes.append({'name': name, 'change': chg, 'note': note_for(name, chg)})

    # 行业主力净流入（东财，best-effort；失败则用宽基涨跌代理，标注口径）
    industry = None
    hosts = ['https://push2.eastmoney.com', 'https://82.push2.eastmoney.com']
    LVL1 = ['农林牧渔','基础化工','钢铁','有色金属','电子','家用电器','食品饮料','纺织服饰',
            '轻工制造','医药生物','公用事业','交通运输','房地产','商贸零售','社会服务','综合',
            '建筑材料','建筑装饰','电力设备','国防军工','计算机','传媒','通信','银行',
            '非银金融','汽车','机械设备','煤炭','石油石化','环保','美容护理']
    for h in hosts:
        url = (h + '/api/qt/clist/get?pn=1&pz=120&po=1&np=1&fltt=2&invt=2&fid=f62'
               '&fs=m%3A90%2Bt%3A2&fields=f12,f14,f3,f62&ut=bd1d9ddb04089700cf9c27f6f7426281')
        txt = curl(url, referer='https://quote.eastmoney.com/')
        if not txt:
            continue
        try:
            items = json.loads(txt)['data']['diff']
            industry = []
            for it in items:
                nm = it.get('f14')
                if nm in LVL1:
                    ind = (it.get('f62') or 0) / 1e8
                    industry.append({'name': nm, 'value': round(ind, 2), 'change': it.get('f3'),
                                     'note': f'{nm}：主力净流入 {ind:+.2f} 亿'})
            industry.sort(key=lambda x: -x['value'])
            if industry:
                print(f'东财行业资金流 OK: {len(industry)} 个行业', flush=True)
                break
        except Exception:
            industry = None
    if not industry:
        # 用宽基指数涨跌作为股票方向代理，subsectors 用主要指数
        industry = [{'name': x['name'], 'value': x['change'] if x['change'] is not None else 0,
                     'change': x['change'], 'note': x['note']} for x in indexes if x['change'] is not None]
        print('东财不可用，股票明细改用宽基指数代理', flush=True)

    st_strength, st_dir, st_dc, _, st_sc = strength_from(idx_changes)
    stock = {
        'label': '股票', 'signal': 'real' if any(x.get('value') is not None for x in industry) and len(industry) > 15 else 'proxy',
        'direction': st_dir, 'direction_cn': st_dc, 'strength': st_strength,
        'strength_cn': st_sc, 'summary': f'{TODAY[5:]} A股：{"上涨" if st_dir=="long" else ("下跌" if st_dir=="short" else "震荡")}，宽基指数平均{"涨" if (sum(v for v in idx_changes if v is not None)/max(1,len([v for v in idx_changes if v is not None])))>=0 else "跌"}。',
        'sub_title': '申万一级行业主力净流入（亿元，正=流入红/负=流出绿）' if len(industry) > 15 else '主要宽基指数涨跌（%，代理口径）',
        'sub_unit': '亿元' if len(industry) > 15 else '%',
        'subsectors': industry, 'indexes': indexes,
    }

    # 2) 债券：国债期货日K涨跌幅
    bond_changes, bond_subs = [], []
    for code, name in BOND_CODES:
        chg, _ = daily_change(code)
        bond_changes.append(chg)
        bond_subs.append({'name': name, 'value': chg if chg is not None else 0,
                          'change': chg, 'comment': note_for(name, chg)})
    b_str, b_dir, b_dc, _, b_sc = strength_from(bond_changes)
    bond = {
        'label': '债券', 'signal': 'proxy', 'direction': b_dir, 'direction_cn': b_dc,
        'strength': b_str, 'strength_cn': b_sc,
        'summary': f'{TODAY[5:]} 国内债市：国债期货主力{"普涨" if b_dir=="long" else ("普跌" if b_dir=="short" else "分化")}，方向以期货涨跌代理资金流向。',
        'sub_title': '国债期货主力涨跌幅（%，期货涨=债券被买入=流入）', 'sub_unit': '%',
        'segments': [{'market': '中国', 'mode': 'price', 'sub_title': '国债期货', 'subsectors': bond_subs}],
    }

    # 3) 外汇：新浪 fx_ 快照
    fx_raw = sina([c for c, _ in FX_CODES] + ['DINIW'])
    fx_subs, fx_changes = [], []
    for code, name in FX_CODES:
        arr = fx_raw.get(code)
        # fx_ 格式: [0]买价 [1]卖价 ... 用最新价 vs 昨收；简化用字段[0]与[?]，稳健起见取涨跌幅字段若存在
        chg = None
        if arr and len(arr) >= 11:
            chg = fnum(arr[10])  # fx_ 格式 [10]=涨跌幅%
        fx_changes.append(chg)
        fx_subs.append({'name': name, 'value': chg if chg is not None else 0, 'note': note_for(name, chg)})
    # 美元指数 DINIW
    dxy = fx_raw.get('DINIW')
    dxy_chg = None
    if dxy and len(dxy) > 4:
        dxy_chg = pct(fnum(dxy[1]), fnum(dxy[5]))  # [1]现价 [5]昨收
    fx_subs.append({'name': '美元指数 DXY', 'value': dxy_chg if dxy_chg is not None else 0,
                    'note': note_for('美元指数', dxy_chg)})
    fx_changes.append(dxy_chg)
    fx_str, fx_dir, fx_dc, _, fx_sc = strength_from(fx_changes)
    fx = {
        'label': '外汇', 'signal': 'proxy', 'direction': fx_dir, 'direction_cn': fx_dc,
        'strength': fx_str, 'strength_cn': fx_sc,
        'summary': f'{TODAY[5:]} 外汇：主要货币对窄幅波动，美元指数{"走强" if (dxy_chg or 0)>0 else "走弱"}，汇率涨跌作为资金方向代理。',
        'sub_title': '主要货币对当日涨跌（%，代理口径）', 'sub_unit': '%', 'subsectors': fx_subs,
    }

    # 4) 大宗商品：日K涨跌幅分组
    comm_groups, comm_changes = [], []
    for gname, symbols in COMMODITY_GROUPS.items():
        items = []
        for s in symbols:
            chg, _ = daily_change(s)
            comm_changes.append(chg)
            items.append({'name': COMMODITY_NAME.get(s, s), 'value': chg if chg is not None else 0,
                          'note': note_for(COMMODITY_NAME.get(s, s), chg)})
        comm_groups.append({'group': gname, 'items': items})
    cm_str, cm_dir, cm_dc, _, cm_sc = strength_from(comm_changes)
    commodity = {
        'label': '大宗商品', 'signal': 'proxy', 'direction': cm_dir, 'direction_cn': cm_dc,
        'strength': cm_str, 'strength_cn': cm_sc,
        'summary': f'{TODAY[5:]} 商品：{"多数上涨" if cm_dir=="long" else ("多数下跌" if cm_dir=="short" else "涨跌互现")}，以主力连续合约日K涨跌代理资金强弱。',
        'sub_title': '各板块主力合约涨跌幅（%，红涨绿跌）', 'sub_unit': '%', 'groups': comm_groups,
    }

    # 5) 加密货币：Gate.io 24h
    crypto_subs, crypto_changes = [], []
    for pair in CRYPTO:
        txt = curl('https://api.gateio.ws/api/v4/spot/tickers?currency_pair=' + pair,
                   referer='https://www.gate.io/')
        chg = None
        try:
            arr = json.loads(txt)
            if arr:
                chg = fnum(arr[0].get('change_percentage'))
        except Exception:
            pass
        crypto_changes.append(chg)
        crypto_subs.append({'name': CRYPTO_NAME[pair], 'code': pair.split('_')[0],
                            'value': chg if chg is not None else 0, 'change': chg,
                            'note': f'{CRYPTO_NAME[pair]}：24h {"涨" if (chg or 0)>=0 else "跌"}{abs(chg or 0):.2f}%'})
        time.sleep(0.15)
    cy_str, cy_dir, cy_dc, _, cy_sc = strength_from(crypto_changes)
    crypto = {
        'label': '加密货币', 'signal': 'proxy', 'direction': cy_dir, 'direction_cn': cy_dc,
        'strength': cy_str, 'strength_cn': cy_sc,
        'summary': f'{TODAY[5:]} 加密：主要币种{"普涨" if cy_dir=="long" else ("普跌" if cy_dir=="short" else "分化")}（Gate.io 24h）。',
        'sub_title': '主流币种 24h 涨跌幅（%，Gate.io 现货）', 'sub_unit': '%', 'subsectors': crypto_subs,
    }

    prev = load_prev(os.path.join(BASE, 'data.json'))
    for c in (stock, bond, fx, commodity, crypto):
        c['prev'] = prev.get(c['label'] and {'股票':'stock','债券':'bond','外汇':'fx','大宗商品':'commodity','加密货币':'crypto'}[c['label']], {'strength': None})

    cats = {'stock': stock, 'bond': bond, 'fx': fx, 'commodity': commodity, 'crypto': crypto}

    # 排序与跨板块解读（模板化，基于当日真实方向）
    order = sorted(cats.items(), key=lambda kv: -kv[1]['strength'])
    rotation = '　'.join(f"{i+1}.{v['label']}({v['strength']},{v['direction_cn']})" for i, (k, v) in enumerate(order))
    top = order[0][1]; bottom = order[-1][1]
    thesis = f'{TODAY[5:]} 资金强度：{top["label"]}居前（{top["strength"]}/100，{top["direction_cn"]}），{bottom["label"]}靠后（{bottom["strength"]}/100，{bottom["direction_cn"]}）。'
    intra = [{'label': v['label'], 'theme': v['summary']} for k, v in
             [('stock',stock),('bond',bond),('fx',fx),('commodity',commodity),('crypto',crypto)]]
    threads = [
        {'title': f'领涨：{top["label"]}', 'detail': top['summary']},
        {'title': f'垫底：{bottom["label"]}', 'detail': bottom['summary']},
        {'title': '股票 vs 债券', 'detail': f'股票{stock["direction_cn"]}（{stock["strength"]}）、债券{bond["direction_cn"]}（{bond["strength"]}）。'},
        {'title': '商品 vs 加密', 'detail': f'商品{commodity["direction_cn"]}（{commodity["strength"]}）、加密{crypto["direction_cn"]}（{crypto["strength"]}）。'},
    ]
    cross = {
        'rotation_cn': rotation, 'intra_themes': intra, 'thesis': thesis,
        'threads': threads, 'narrative': '',
        'key_risk': '本看板方向以行情涨跌作代理信号，非交易所真实资金流；行业主力净流入来自东财，接口不可用时以宽基指数代理。数据仅供参考。',
    }

    data = {
        'date': TODAY,
        'updated_at': NOW.strftime('%Y-%m-%dT%H:%M:%S+08:00'),
        'as_of': f'【{TODAY}（{WEEK}）自动取数】新浪财经期货/指数/外汇日K与快照 + Gate.io 现货 24h + 东财行业资金流（best-effort）。股票方向用宽基指数、债券用国债期货、外汇用汇率、商品用主力合约、加密用24h涨跌，均为代理信号；正=流入/上涨(红)，负=流出/下跌(绿)。',
        'legend': {
            'real': '真实资金流数据（东财行业主力净流入，接口可用时）',
            'proxy': '代理信号（债券期货、汇率、商品涨跌、加密24h）',
        },
        'categories': cats,
        'cross_asset': cross,
        'sources': [
            '新浪财经期货日K InnerFuturesNewService.getDailyKLine',
            '新浪财经实时行情 hq.sinajs.cn（指数/外汇）',
            'Gate.io 现货 API /api/v4/spot/tickers',
            '东方财富行业资金流 push2.eastmoney.com（可用性依赖网络）',
        ],
    }

    out = os.path.join(BASE, 'data.json')
    json.dump(data, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    print(f'data.json 写入完成：{out}', flush=True)

    # 完整性自检
    assert all(k in cats for k in ['stock','bond','fx','commodity','crypto'])
    assert len(intra) == 5 and len(threads) == 4 and len(data['sources']) >= 3
    for k, c in cats.items():
        assert c['strength'] is None or isinstance(c['strength'], int), k
    print('=== SCHEMA OK ===', flush=True)

if __name__ == '__main__':
    main()
