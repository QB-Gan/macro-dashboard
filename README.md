# 宏观流动性与产业周期顺势交易看板

面向 **安卓手机（PWA 桌面全屏图标）+ 电脑桌面端（多栏投研指挥台）** 的零成本个人投研终端。完全基于免费公开数据源（FRED、Yahoo Finance、DefiLlama、Alternative.me、CoinGecko、Polymarket Gamma API），围绕 **「宏观流动性总闸 → 产业周期与估值拥挤度 → 顺势交易信号」** 构建，核心覆盖：

- **宏观流动性**：美联储净流动性（`WALCL - TGA - RRP`）、Polymarket FOMC 议息押注与 `2Y - DFF` 利差、高收益债信用利差 `HY OAS`、美元指数 `DXY`、`VIX`、`10Y-2Y` 利差、`NFCI`
- **美股与产业周期**：`SPY / QQQ / SOXX / NVDA` 均线顺势表、股债风险溢价 `ERP`、美联储 Z.1 居民股票占比（季度滞后标注）、`RSP/SPY` 市场广度与 Mag 7 集中度、半导体周期 `SOXX/SPY` 与 `NVDA/QQQ`
- **黄金定价锚**：`GLD` vs 10Y 实际利率 `TIPS`（默认倒序叠加）、10Y 通胀预期 `Breakeven`、`GLD/TLT`、铜金比 `Copper/Gold`
- **加密流动性与 MSTR / `MSTZ` 做空观察专窗**：全球稳定币市值及 30 日净增速、MSTR 隐含 `mNAV`（支持 Basic / 完全稀释 EV 切换及历史分位）、`MSTR/BTC` 相对强弱拐点（MA10/MA20）、`MSTZ` 趋势与 `MSTR` 20D 实现波动率、2x 反向 ETF 每日再平衡损耗预警、恐慌贪婪指数与 `BTC.D`
- **跨资产双轴叠加实验室**：任意两条指标同图双轴对比，支持右轴倒序、起点归一化与皮尔逊相关系数计算

---

## 本地开发

### 1. 生成最新静态数据快照（Python ETL）

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r scripts/requirements.txt
python3 scripts/fetch_data.py
```

脚本会拉取公开金融数据并写入 `public/data/dashboard.json` 与 `public/data/history/{macro,equities,gold,crypto}.json`（当网络不可用时可使用内置兜底/演示模式）。

### 2. 启动前端开发服务器

```bash
npm install
npm run dev
```

构建生产静态包：

```bash
npm run build
```

---

## 零成本部署方案

### 架构 A：GitHub Actions + GitHub Pages（全自动定时更新）

1. 在**个人电脑**将本仓库推送到个人 GitHub 仓库（切勿在安装办公终端管控软件的设备上执行个人仓库操作）。
2. 在仓库 `Settings → Pages` 中将 Source 设为 **GitHub Actions**。
3. `.github/workflows/update_and_deploy.yml` 会定时运行 `python3 scripts/fetch_data.py`，自动构建前端（`base: './'`）并发布至 GitHub Pages。

### 架构 B：Cloudflare Pages 静态部署（移动端直连更稳）

1. 在个人电脑运行一次数据更新与构建：
   ```bash
   python3 scripts/fetch_data.py
   npm run build
   ```
2. 使用 Wrangler CLI 直接将 `dist/` 发布到 Cloudflare Pages：
   ```bash
   npx wrangler pages deploy dist --project-name macro-liquidity-terminal
   ```
3. 也可绑定自定义域名，解决部分移动网络直连 GitHub Pages 较慢的问题。

---

## 安卓 Chrome 安装 PWA

1. 在安卓手机使用 **Chrome** 浏览器打开部署后的看板网址。
2. 点击右上角菜单 `⋮` → 选择 **「添加到主屏幕」 / 「安装应用」**。
3. 桌面生成独立应用图标，打开即为无地址栏的全屏终端界面；内置 `sw.js` 对静态资源做缓存优先、对 `./data/*.json` 做网络优先并保留最近一次离线快照。

---

## 自定义评分阈值与 MSTR 持仓基线

- **宏观打分权重与警戒线**：编辑 `scripts/scoring_config.json`，可自由调整四维权重（默认 `35% / 25% / 20% / 20%`）、`HY OAS` 阈值（默认 `3.5% / 4.5%`）、`mNAV` 区间阈值等。
- **MSTR 持仓与股本基线**：当 Strategy 发布新 SEC 8-K 增持或 ATM 增发公告时，更新 `scripts/mstr_baseline.json` 中的 `holdings_btc`、`basic_shares_m`、`diluted_shares_m`、`net_debt_pref_usd_b` 及 `holdings_as_of` 日期即可。
