# -*- coding: utf-8 -*-
"""代码与回测练习 · 股市学堂：第 1 章课程、测验与学习进度。

内容只做知识与模拟练习，不构成投资建议，不荐股、不收费。
进度写在每个用户自己的 `数据/用户/<uid>.db` 的 learn_progress 表。
"""
import datetime

import 用户库

PASS_CORRECT = 2  # 每课 3 题，答对 2 题算通过

CHAPTERS = [
    {
        "id": "c1",
        "title": "第一章 · 股市入门",
        "subtitle": "从一张股票凭证，到一次完整的模拟练习。",
        "lessons": [
            {
                "id": "c1l1",
                "title": "股票是什么：公司、交易所与价格",
                "subtitle": "先弄懂你买的到底是什么。",
                "minutes": 8,
                "public": True,
                "html": r"""
<h3>1. 股票是所有权，不是一张“涨跌彩票”</h3>
<p>公司需要资金扩张，会把所有权拆成很多份，每一份就是一股股票。买入一股，意味着你成为这家公司的极小股东，享有对应的剩余收益权和投票权，也承担经营失败的风险。</p>
<p>股票不是存款，没有保本和固定利息；它的价格由买卖双方在交易所连续竞价形成，短期会受情绪、资金、消息影响，长期才更接近企业盈利和现金流。</p>

<h3>2. 一级市场与二级市场</h3>
<table>
<tr><th>市场</th><th>谁在交易</th><th>钱流向哪里</th></tr>
<tr><td>一级市场</td><td>公司发行新股、投资者认购</td><td>进入公司，用于经营</td></tr>
<tr><td>二级市场</td><td>投资者之间买卖已发行的股票</td><td>在投资者之间转手</td></tr>
</table>
<p>IPO（首次公开发行）是一级市场的重要事件；上市之后，大家在交易所里买卖，就是二级市场。我们平时说的“炒股”，基本发生在二级市场。</p>

<h3>3. 交易所、指数与参与者</h3>
<p>A 股主要在上海、深圳、北京交易所交易；港股在香港交易所；美股在纽交所、纳斯达克等。交易所提供撮合、信息披露和规则执行。</p>
<p>指数是一篮子股票的整体表现，例如沪深 300、标普 500、恒生指数。指数不是一只可以直接买的股票，但可以通过指数基金等工具跟踪。</p>
<p>市场参与者包括个人、公募/私募基金、保险、券商自营、外资、做市商等。不同参与者的资金规模、期限和约束不同，所以同一消息带来的反应也不同。</p>

<h3>4. 价格为什么会动</h3>
<ul>
<li><b>基本面：</b>盈利、增长、现金流、行业景气、竞争格局。</li>
<li><b>资金面：</b>利率、流动性、风险偏好、资金进出。</li>
<li><b>情绪面：</b>新闻、预期差、从众心理、短期博弈。</li>
<li><b>规则面：</b>涨跌停、停牌、指数调整、交易成本。</li>
</ul>
<div class="callout">短期价格是“边际买卖双方”的成交结果，不等于公司价值的精确刻度。把一次上涨当成能力证明，是新手最常见的错觉。</div>

<h3>5. 模拟盘里对应什么</h3>
<p>本站用虚拟额度 u 记账：买入时按汇率把 u 折算成标的币种，卖出时回到标的币种钱包；还有单独的币种兑换工具。所有额度都是虚拟的，不与真实账户关联。</p>
<div class="warn">本课只解释概念，不构成投资建议。任何标的、策略和收益展示都只是学习材料。</div>
""",
                "quiz": [
                    {"q": "买股票本质上是买什么？", "options": ["借钱给公司，收固定利息", "公司所有权的一部分", "交易所发行的存款凭证", "一种保本理财"], "answer": 1,
                     "explain": "股票代表公司所有权的份额，收益不固定，也不保本。"},
                    {"q": "公司第一次公开发行股票并上市，通常称为什么？", "options": ["增发", "回购", "IPO", "分红"], "answer": 2,
                     "explain": "IPO 是首次公开发行；增发是上市后再融资，回购是公司买回股票。"},
                    {"q": "指数的主要作用是什么？", "options": ["保证投资者获得收益", "描述一篮子股票的整体表现", "预测某只股票明天的价格", "替代交易所进行撮合"], "answer": 1,
                     "explain": "指数是统计口径，用来观察市场或某类股票的整体走势，不保证收益。"},
                ],
            },
            {
                "id": "c1l2",
                "title": "交易规则：T+1、涨跌停、手数与订单",
                "subtitle": "同一笔买卖，规则不同，结果完全不同。",
                "minutes": 10,
                "public": False,
                "html": r"""
<h3>1. 交易时间与 T+1</h3>
<p>A 股常规交易时间为工作日 9:30–11:30、13:00–15:00；开盘前有集合竞价。A 股股票通常实行 <b>T+1</b>：今天买入的股票，下一个交易日才能卖出。港股、美股通常支持 T+0（当日回转），但交收周期和费用不同。</p>
<p>“T+1”只约束股票卖出，不影响资金到账和再买入的规则；具体以交易所和券商为准。模拟盘为了练习方便，可能不强制 T+1，交易前要看页面说明。</p>

<h3>2. 涨跌停与价格笼子</h3>
<p>A 股主板普通股票通常有 ±10% 的日涨跌幅限制，创业板/科创板部分标的为 ±20%，北交所部分为 ±30%，ST 股票通常更窄；新股上市初期可能不设涨跌幅。港股、美股没有统一的日涨跌幅限制，但会有波动调节机制。</p>
<p>涨跌停不是“到价一定能成交”：封单很大时可能买不到，跌停时可能卖不出。规则会调整，实盘前应查最新规则。</p>

<h3>3. 一手是多少</h3>
<ul>
<li>A 股买入通常以 100 股为一手，卖出可以零股卖出（以券商规则为准）。</li>
<li>港股按“每手股数”交易，不同公司每手 100、500、1000 股不等。</li>
<li>美股通常可以按 1 股买入，部分券商支持碎股。</li>
</ul>
<p>模拟盘里，买入金额按 u 计算，再按价格和汇率折算成份额；所以你会看到小数份额，这是模拟记账的结果。</p>

<h3>4. 订单类型</h3>
<table>
<tr><th>订单</th><th>含义</th><th>常见用途</th></tr>
<tr><td>市价单</td><td>以当前可成交的最优价格立即成交</td><td>追求成交速度，接受价格滑点</td></tr>
<tr><td>限价单</td><td>指定一个价格，只在该价格或更好时成交</td><td>控制成交价格，可能不成交</td></tr>
<tr><td>止损单</td><td>触发价到达后转为市价/限价卖出</td><td>控制亏损，但跳空时可能失效</td></tr>
</table>
<p>“限价”不是“保证成交”；“市价”也不是“保证价格”。流动性差时，滑点会明显放大。</p>

<h3>5. 费用与交收</h3>
<p>交易成本包括佣金、印花税（部分市场）、过户费、平台费等。频繁交易时，费用会显著侵蚀收益。交收是“钱券两清”的过程，A 股股票 T+1 可卖、资金通常 T+1 可取（以券商为准）；美股自 2024 年起普遍为 T+1 交收。</p>
<div class="callout">先算成本，再谈收益。一个策略如果扣掉费用后没有优势，就不值得执行。</div>
""",
                "quiz": [
                    {"q": "A 股普通股票当日买入，通常什么时候可以卖出？", "options": ["当天", "下一个交易日", "两个交易日后", "随时，没有限制"], "answer": 1,
                     "explain": "A 股股票通常实行 T+1，当日买入下一交易日才能卖出。"},
                    {"q": "限价单的含义是？", "options": ["一定能在指定价格成交", "只在指定价格或更好时成交", "按收盘价成交", "由交易所替你决定价格"], "answer": 1,
                     "explain": "限价单控制价格边界，不保证成交；可能因为价格没到而挂单。"},
                    {"q": "A 股买入股票通常的最小单位是？", "options": ["100 股（一手）", "1 股", "10 股", "1000 股"], "answer": 0,
                     "explain": "A 股买入通常以 100 股为一手；卖出零股规则以券商为准。"},
                ],
            },
            {
                "id": "c1l3",
                "title": "看懂 K 线与成交量",
                "subtitle": "把价格走势翻译成可观察的结构。",
                "minutes": 9,
                "public": False,
                "html": r"""
<h3>1. 一根 K 线包含四个价格</h3>
<p>K 线记录一个周期内的开盘价、最高价、最低价、收盘价（OHLC）。实体是开盘与收盘之间的区域，上影线是最高价到实体顶部的距离，下影线是最低价到实体底部的距离。</p>
<ul>
<li><b>阳线：</b>收盘价高于开盘价，实体通常用上涨色表示。</li>
<li><b>阴线：</b>收盘价低于开盘价，实体通常用下跌色表示。</li>
<li><b>十字星：</b>开盘与收盘接近，说明多空在该周期内势均力敌。</li>
</ul>
<p>同一段行情，用日线、周线、分钟线看，结论可能完全不同。先确定你的交易周期，再看对应级别的 K 线。</p>

<h3>2. 成交量说明“参与度”</h3>
<p>成交量是周期内成交的股数或金额。价格上涨且成交量放大，通常说明参与度提高；价格上涨但成交量萎缩，可能说明追价意愿不足。但成交量不告诉你“谁在买、为什么买”，不能单独作为买卖依据。</p>
<div class="callout">量价关系是概率线索，不是确定性信号。同样的放量上涨，在趋势初期和趋势末端含义可能相反。</div>

<h3>3. 趋势、支撑与阻力</h3>
<p>上升趋势常表现为更高的高点与更高的低点；下降趋势相反；横盘则是区间震荡。支撑是价格下跌时可能获得需求支撑的区域，阻力是上涨时可能遇到供给压力的区域。</p>
<p>支撑/阻力是“区域”而不是精确到分的线。它们来自前期成交密集区、整数关口、均线等，但被突破后也可能角色互换。不要用一条线解释所有行情。</p>

<h3>4. 常见形态与它们的局限</h3>
<p>头肩顶、双底、三角形、旗形等形态，本质是对价格结构的命名。形态识别带有主观性，事后看图很容易“看出”规律，事前却未必。回测时要避免未来函数和过度拟合。</p>
<p>均线是价格的平滑，常见 MA5/MA20/MA60；均线交叉是滞后信号，震荡市容易反复打脸。任何指标都只是对历史价格的再加工。</p>

<h3>5. 练习方法</h3>
<ol>
<li>选一个标的，固定周期，标出最近 60 根 K 线的高低点结构。</li>
<li>写下“如果价格到这里，我会怎么做；如果不如预期，我在哪里退出”。</li>
<li>用模拟盘执行，记录理由、结果和情绪，而不是只看盈亏。</li>
</ol>
<div class="warn">K 线分析不能预测未来，也不构成投资建议。它的价值在于帮助你结构化观察和约束交易。</div>
""",
                "quiz": [
                    {"q": "阳线的实体表示什么？", "options": ["收盘价高于开盘价", "收盘价低于开盘价", "最高价等于最低价", "成交量放大"], "answer": 0,
                     "explain": "阳线是收盘价高于开盘价；实体范围就是开盘与收盘之间的价格区间。"},
                    {"q": "成交量放大通常说明什么？", "options": ["价格一定上涨", "主力一定在买入", "该周期的参与度提高", "未来一定继续放量"], "answer": 2,
                     "explain": "成交量只反映成交活跃度，不能单独判断方向或主力行为。"},
                    {"q": "支撑位更准确的理解是？", "options": ["一个绝对不会跌破的价格", "一个需求可能增强的价格区域", "交易所规定的价格", "一条必须精确到分的线"], "answer": 1,
                     "explain": "支撑是区域概念，来自历史成交和供需，不是绝对不会跌破的点。"},
                ],
            },
            {
                "id": "c1l4",
                "title": "基本面：三张表与三个比率",
                "subtitle": "价格之外，公司靠什么赚钱。",
                "minutes": 11,
                "public": False,
                "html": r"""
<h3>1. 先理解生意，再看数字</h3>
<p>基本面分析的起点不是公式，而是问题：公司卖什么、卖给谁、为什么客户愿意付钱、竞争对手是谁、行业在扩张还是萎缩。看不懂生意模式，财务指标很容易被误读。</p>
<p>常见商业模式包括产品型、订阅型、平台型、项目型、周期型。不同模式的收入确认、现金流节奏和风险点不同，不能用一个 PE 标准套所有公司。</p>

<h3>2. 三张财务报表</h3>
<table>
<tr><th>报表</th><th>看什么</th><th>常见陷阱</th></tr>
<tr><td>利润表</td><td>收入、毛利、费用、净利润</td><td>一次性收益、应收账款堆积、费用资本化</td></tr>
<tr><td>资产负债表</td><td>资产、负债、股东权益</td><td>商誉减值、隐性负债、存货跌价</td></tr>
<tr><td>现金流量表</td><td>经营/投资/筹资现金流</td><td>经营现金流长期低于净利润</td></tr>
</table>
<p>三张表要连起来看：利润增长是否带来现金？扩张是靠经营现金还是靠借债/增发？应收账款和存货的增长是否快于收入？</p>

<h3>3. 三个常用比率</h3>
<ul>
<li><b>PE（市盈率）= 股价 / 每股收益：</b>市场愿意为 1 元利润付多少钱。高 PE 可能反映高增长预期，也可能反映过度乐观；周期股在盈利高点时 PE 反而可能很低。</li>
<li><b>PB（市净率）= 股价 / 每股净资产：</b>常用于银行、保险、重资产行业；轻资产公司的账面价值参考意义较弱。</li>
<li><b>ROE（净资产收益率）= 净利润 / 平均净资产：</b>衡量股东投入资本的回报效率。高 ROE 要拆解：是高利润率、高周转，还是高杠杆？</li>
</ul>
<div class="callout">比率是提问的起点，不是结论。PE 低不等于便宜，ROE 高不等于安全，关键看质量和可持续性。</div>

<h3>4. 常见的基本面陷阱</h3>
<ul>
<li>只看净利润，不看经营现金流和自由现金流。</li>
<li>把一次性资产出售、补贴或投资收益当成主营增长。</li>
<li>忽视行业周期，在景气顶点用低 PE 说服自己。</li>
<li>用“故事”替代可验证的数据，忽略竞争格局和资本开支。</li>
</ul>

<h3>5. 模拟盘里的练习</h3>
<p>选一个你熟悉的行业，写下三家公司的收入来源、主要成本、竞争对手和最近三年经营现金流。再用模拟盘小额买入，跟踪你的假设是否被财报验证，而不是只看股价。</p>
<div class="warn">本课不推荐任何公司或行业，也不构成投资建议。财务数据请以公司公告和交易所披露为准。</div>
""",
                "quiz": [
                    {"q": "PE（市盈率）的分母是？", "options": ["每股净资产", "每股收益", "每股现金流", "每股股息"], "answer": 1,
                     "explain": "PE = 股价 / 每股收益；PB 的分母才是每股净资产。"},
                    {"q": "ROE 衡量的是？", "options": ["公司收入规模", "净利润相对净资产的回报效率", "股价波动率", "负债总额"], "answer": 1,
                     "explain": "ROE = 净利润 / 平均净资产，反映股东资本的回报效率。"},
                    {"q": "经营现金流长期明显低于净利润，通常提示什么？", "options": ["需要进一步检查应收账款、存货或收入质量", "公司一定在造假", "利润一定真实", "可以忽略，因为利润更重要"], "answer": 0,
                     "explain": "现金流与利润长期背离是风险信号，需要查原因，但不能直接等同于造假。"},
                ],
            },
            {
                "id": "c1l5",
                "title": "风险与仓位：先活下来",
                "subtitle": "决定长期结果的，往往不是选股，而是亏损控制。",
                "minutes": 10,
                "public": False,
                "html": r"""
<h3>1. 风险不只是“跌了”</h3>
<ul>
<li><b>市场风险：</b>系统性下跌，分散也难完全避免。</li>
<li><b>个股风险：</b>业绩暴雷、造假、政策变化、流动性枯竭。</li>
<li><b>操作风险：</b>追涨杀跌、频繁交易、下错单、杠杆失控。</li>
<li><b>模型风险：</b>回测过拟合、未来函数、样本外失效。</li>
</ul>
<p>风险管理的目标不是消灭波动，而是避免一次错误把你淘汰出局。</p>

<h3>2. 仓位是风险的第一道闸门</h3>
<p>一个常用的思考框架：先定“这笔交易最多亏多少”，再倒推仓位。例如总资金 100,000u，单笔风险预算 1%（1,000u），若止损距离为 10%，那么仓位上限约为 10,000u。仓位不是“我看好就满仓”，而是“错了也不会伤筋动骨”。</p>
<div class="callout">先想清楚“错了怎么办”，再想“对了能赚多少”。顺序反了，仓位就会失控。</div>

<h3>3. 止损与分散</h3>
<p>止损是事先设定的退出规则，不是事后找理由。它可以按价格、波动率、时间或逻辑失效来设定；跳空和流动性差时，止损可能以更差的价格成交。分散能降低个股风险，但不能消除系统性风险；相关性高的标的，分散效果有限。</p>

<h3>4. 最大回撤与恢复难度</h3>
<p>最大回撤是从历史峰值到后续谷底的最大跌幅。回撤 10% 需要上涨约 11.1% 才回到原点；回撤 50% 需要上涨 100%。回撤越深，恢复越难，也越容易引发情绪化操作。</p>
<table>
<tr><th>回撤</th><th>回到原点所需涨幅</th></tr>
<tr><td>-10%</td><td>+11.1%</td></tr>
<tr><td>-20%</td><td>+25%</td></tr>
<tr><td>-50%</td><td>+100%</td></tr>
</table>

<h3>5. 交易日志与复盘</h3>
<p>记录每次交易的理由、仓位、止损、结果和情绪。复盘时问：当时的假设是什么？证据变了吗？是规则问题还是执行问题？只记录盈亏，学不到可复用的东西。</p>
<p>模拟盘的最大价值，是让你在没有真实损失的情况下，暴露自己的冲动、侥幸和纪律问题。把模拟盘当成“练习场”，而不是“证明自己很厉害的地方”。</p>
<div class="warn">本课是风险教育，不构成投资建议。任何策略都有失效的可能，历史表现不代表未来。</div>
""",
                "quiz": [
                    {"q": "单笔交易的风险预算，常见做法是控制在总资金的多少？", "options": ["10%–20%", "1%–2%", "50%", "全部"], "answer": 1,
                     "explain": "常见框架是把单笔最大亏损控制在总资金的 1%–2%，具体取决于策略和承受力。"},
                    {"q": "止损的正确理解是？", "options": ["事先设定的退出规则", "亏损后临时决定", "只在盈利时使用", "保证不会亏损"], "answer": 0,
                     "explain": "止损应在交易前设定，用来约束单笔风险；它不能保证成交价格。"},
                    {"q": "最大回撤是指？", "options": ["当天最大跌幅", "账户总收益", "从峰值到后续谷底的最大跌幅", "交易次数"], "answer": 2,
                     "explain": "最大回撤衡量的是历史峰值到之后谷底的最大跌幅，反映极端风险。"},
                ],
            },
        ],
    },
]

ROADMAP = [
    ("延伸一", "数据与工具", "自己搭数据管道、写回测框架、做自动复盘记录"),
    ("延伸二", "从模拟到真实", "心理、纪律与小资金的真实成本（成年后再说）"),
]


# ---- 扩展课程（第 2–4 章）：单独放 学习_扩展.py，加载失败不影响主站 ----
try:
    from 学习_扩展 import EXTRA_CHAPTERS as _EXTRA
    _have = {c["id"] for c in CHAPTERS}
    CHAPTERS = CHAPTERS + [c for c in _EXTRA if c["id"] not in _have]
except Exception as _e:  # noqa
    _EXTRA = []

def _lessons():
    for ch in CHAPTERS:
        for ls in ch["lessons"]:
            yield ch, ls


def find_lesson(lesson_id):
    for ch, ls in _lessons():
        if ls["id"] == lesson_id:
            return ch, ls
    raise LookupError("课程不存在")


def _progress(uid):
    if not uid:
        return {}
    conn = 用户库.connect(uid)
    try:
        rows = conn.execute(
            "SELECT lesson_id, status, score, updated_at FROM learn_progress"
        ).fetchall()
        return {r["lesson_id"]: dict(r) for r in rows}
    finally:
        conn.close()


def catalog(uid=None):
    prog = _progress(uid)
    chapters = []
    total = 0
    done = 0
    for ch in CHAPTERS:
        lessons = []
        for ls in ch["lessons"]:
            total += 1
            p = prog.get(ls["id"], {})
            status = p.get("status") or "not_started"
            if status == "completed":
                done += 1
            lessons.append({
                "id": ls["id"],
                "title": ls["title"],
                "subtitle": ls["subtitle"],
                "minutes": ls["minutes"],
                "public": bool(ls["public"]),
                "locked": (not ls["public"]) and (not uid),
                "status": status,
                "score": p.get("score"),
            })
        chapters.append({
            "id": ch["id"],
            "title": ch["title"],
            "subtitle": ch["subtitle"],
            "lessons": lessons,
        })
    return {
        "ok": True,
        "chapters": chapters,
        "roadmap": [{"title": a, "subtitle": b, "detail": c} for a, b, c in ROADMAP],
        "total": total,
        "completed": done,
        "logged_in": bool(uid),
    }


def get_lesson(lesson_id, logged_in=False, uid=None):
    ch, ls = find_lesson(lesson_id)
    if not ls["public"] and not logged_in:
        raise PermissionError("登录后继续学习")
    p = _progress(uid).get(ls["id"], {}) if uid else {}
    return {
        "ok": True,
        "id": ls["id"],
        "chapter": ch["title"],
        "title": ls["title"],
        "subtitle": ls["subtitle"],
        "minutes": ls["minutes"],
        "public": bool(ls["public"]),
        "html": ls["html"],
        "quiz": [{"q": q["q"], "options": list(q["options"])} for q in ls["quiz"]],
        "status": p.get("status") or "not_started",
        "score": p.get("score"),
    }


def mark_progress(uid, lesson_id, status="in_progress"):
    if not uid:
        raise PermissionError("请先登录")
    if status not in ("in_progress",):
        raise ValueError("状态不合法")
    find_lesson(lesson_id)
    conn = 用户库.connect(uid)
    try:
        row = conn.execute(
            "SELECT status FROM learn_progress WHERE lesson_id=?", (lesson_id,)
        ).fetchone()
        if row and row["status"] == "completed":
            return {"ok": True, "lesson_id": lesson_id, "status": "completed"}
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            """INSERT INTO learn_progress(lesson_id, status, score, updated_at)
               VALUES(?,?,NULL,?)
               ON CONFLICT(lesson_id) DO UPDATE SET status=excluded.status, updated_at=excluded.updated_at""",
            (lesson_id, status, now),
        )
        conn.commit()
        return {"ok": True, "lesson_id": lesson_id, "status": status}
    finally:
        conn.close()


def submit_quiz(uid, lesson_id, answers):
    if not uid:
        raise PermissionError("请先登录")
    ch, ls = find_lesson(lesson_id)
    qs = ls["quiz"]
    if not isinstance(answers, list) or len(answers) != len(qs):
        raise ValueError("答案数量不对")
    picked = []
    for x in answers:
        try:
            v = int(x)
        except (TypeError, ValueError):
            raise ValueError("答案格式不对")
        if v < 0 or v >= len(qs[len(picked)]["options"]):
            raise ValueError("答案选项超出范围")
        picked.append(v)
    correct = 0
    detail = []
    for i, q in enumerate(qs):
        ok = picked[i] == q["answer"]
        correct += 1 if ok else 0
        detail.append({
            "ok": ok,
            "your": picked[i],
            "answer": q["answer"],
            "explain": q["explain"],
        })
    score = round(correct / len(qs) * 100, 1)
    passed = correct >= PASS_CORRECT
    new_status = "completed" if passed else "in_progress"
    conn = 用户库.connect(uid)
    try:
        row = conn.execute(
            "SELECT status, score FROM learn_progress WHERE lesson_id=?", (lesson_id,)
        ).fetchone()
        old_status = row["status"] if row else None
        old_score = row["score"] if row and row["score"] is not None else None
        final_status = "completed" if old_status == "completed" else new_status
        final_score = score if old_score is None else max(old_score, score)
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            """INSERT INTO learn_progress(lesson_id, status, score, updated_at)
               VALUES(?,?,?,?)
               ON CONFLICT(lesson_id) DO UPDATE SET
                 status=excluded.status, score=excluded.score, updated_at=excluded.updated_at""",
            (lesson_id, final_status, final_score, now),
        )
        conn.commit()
    finally:
        conn.close()
    return {
        "ok": True,
        "lesson_id": lesson_id,
        "score": score,
        "correct": correct,
        "total": len(qs),
        "passed": passed,
        "status": final_status,
        "detail": detail,
    }
