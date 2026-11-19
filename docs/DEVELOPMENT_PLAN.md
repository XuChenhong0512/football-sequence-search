# 足球比赛回合检索与复盘系统：从零开发计划

> 第 1～10 步已实现。手动输入和自然语言输入都能检索所选比赛并查看证据与回放。第 10 步已用模拟响应验证，默认离线运行。下一步是第 11 步的检索、真实模型解析质量与规模评估。[第 10 步验证记录](../reports/natural_language_validation.md)

## 1. 最终要跑通的系统

用户输入自然语言，或者手动选择条件 → 系统生成并校验结构化查询 → 在真实 StatsBomb 比赛事件中检索按顺序发生的动作 → 返回可追溯的原始事件证据 → 在静态二维球场上画出已记录的动作起点和终点 → 展示当前结果的统计概览。

首版完成标准：

- 能从固定版本的数据清单重新下载、清洗并建立本地数据。
- 手动查询和自然语言查询都调用同一套校验器与检索器。
- 检索同时支持动作顺序、实际执行球队、同一比赛／period／官方 possession、区域和可选时间窗口。
- 每条结果给出比赛、时间、目标球队、原始事件 ID、满足各步条件的理由，以及两步之间的其他事件。
- 静态二维图只表示源数据记录的位置；没有记录的连续移动不能靠连线伪造。
- 全量扫描、索引检索和小样本独立参照在测试集上结果一致；自然语言解析有单独评估。
- 删除本地数据库后，另一位开发者可以照 README 重建并运行应用。

补充功能进度：事件逐步播放、事件高亮、静态 PNG 导出已完成；球队比较仍不纳入首版。回放只对记录的动作端点进行示意插值。暂不做相似回合、夺回球权后的连续进攻判定、22 人连续移动动画或阵型变化推断。

## 2. 技术结构与模块边界

项目使用 Python 3.12、uv、SQLite、pytest、Streamlit 和 Matplotlib。SQLite 保存规范化事件，检索比较全量扫描与“倒排索引筛候选 + 序列验证”。可选的 OpenAI Responses API 通过现有 HTTP 客户端调用，负责把自然语言翻译成候选查询条件。

~~~text
StatsBomb 固定版本 JSON
    ↓ 下载、校验文件、审计
原始文件 → 规范化 Event → SQLite / 官方分组
                              ↓
用户手动填写 ──────────────→ QueryValidator
用户自然语言 → ModelClient ─→ QueryValidator
                              ↓
                       PatternQuery
                              ↓
                 ScanSearch / SequenceIndex
                              ↓
                         SearchResult
                              ↓
             结果列表 / 事件证据 / 二维图 / 统计
~~~

目标仓库结构如下。文件在开始实现对应功能时创建，不需要先做空目录：

~~~text
football-sequence-search/
  README.md
  pyproject.toml
  uv.lock
  .python-version
  .gitignore
  app.py
  src/football_sequence_search/
    cli.py
    source.py
    models.py
    normalize.py
    repository.py
    zones.py
    query.py
    matcher.py
    reference_search.py
    scan_search.py
    sequence_index.py
    workspace.py         # 已实现：单场比赛范围、索引复用与查询统计
    pitch.py
    stats.py
    ai_parser.py
    model_client.py
  data/
    manifests/dev.json
    manifests/full.json
    raw/                 # 本地生成，不提交
    processed/           # 本地生成，不提交
  docs/
    data_contract.md
    query_contract.md
  examples/
    query.json
  tests/
    fixtures/
    test_normalize.py
    test_query.py
    test_matcher.py
    test_index.py
    test_pitch.py
    test_ai_parser.py
    test_integration.py
  evals/
    retrieval_cases.json
    benchmark_queries.json
    ai_questions.jsonl
  reports/
    data_audit.md
    benchmark.md
    ai_eval.md
~~~

开发开始前，两人先固定三个接口，后续修改接口时同步修改调用方与测试：

~~~python
normalize_event(raw: dict, match_id: int, source_path: str) -> Event
validate_query(raw: dict, available_teams: set[int]) -> PatternQuery
search(query: PatternQuery) -> list[SearchResult]
~~~

## 3. 先统一的检索语义

这部分是实现的共同契约。第 2～5 步用真实数据核对后，将最终定义写入 docs/data_contract.md 和 docs/query_contract.md。

### 3.1 事件、官方分组和时间

- Event 保存比赛 ID、原始事件 UUID、原始 index、period、period 内 timestamp 毫秒、事件类型、实际执行队 team、上游 possession 和 possession_team、起点、适用动作的终点、来源文件。match_id 从比赛文件名或元数据取得，不假设每条原始事件都带此字段。
- 按原始 index 排序，不能只按 timestamp 排序；同一时间可能出现多个不同事件。时间限制用同一 period 内的 timestamp 计算。
- 官方分组键是 (match_id, period, possession)。同一官方 possession 可能含双方动作，不能把 possession_team 当作每条事件的实际执行队。
- 搜索步骤由同一个目标队实际执行，按 index 严格递增且不复用事件。步骤之间允许其他事件，包括对方动作；详情必须显示这些事件。
- 首版普通进攻检索只使用 period 1～4。period 5 如存在，保留在原始数据和审计中，但不参与该检索。
- 官方 possession 只是搜索边界。结果名称用“同一官方分组中的动作序列”，不声称整段一直由目标队控球。

### 3.2 查询条件

首版支持 1～5 步；动作词表先固定为 pass、carry、shot、pass_or_carry。pass 表示出现 Pass 事件，不自动表示成功传球。区域条件必须同时写明区域名和检查 start 还是 end；缺少所需坐标的事件不能满足区域条件。

公开的 [StatsBomb 坐标说明](https://github.com/hudl/open-data/issues/7)指出事件坐标相对于该事件的执行队，x=120 是对手球门线；[StatsBomb 的绘图说明](https://blogarchive.statsbomb.com/articles/soccer/doing-more-with-statsbomb-data-in-r/)使用 0～120 的 x 和 0～80 的 y，并指出 y=0 是左侧。首版区域按执行队进攻视角自定义为 left_channel: 0≤y<32、center_channel: 32≤y<48、right_channel: 48≤y≤80；这三个区间是本项目的操作性定义，不是 StatsBomb 自带的战术标签。数据中有越界坐标，越界点保留并计入审计，但不满足这些空间过滤条件。

目标查询格式：

~~~json
{
  "team_id": null,
  "steps": [
    {"action": "pass_or_carry", "zone": "right_channel", "point": "start"},
    {"action": "shot", "zone": null, "point": null}
  ],
  "max_duration_ms": 15000,
  "same_official_possession": true
}
~~~

- team_id 为 null 时，对实际执行队分别检索。结果唯一键采用 (match_id, period, possession, target_team_id)，以免同一官方分组里两队的合法结果相互覆盖；同一唯一键至多返回一条证据链。
- same_official_possession 在首版只能是 true。false、未知动作、未知区域、未知字段、空步骤、过长步骤或负时限应返回可解释的校验错误。
- max_duration_ms 为 null 表示在同一官方分组内不设额外秒数限制；为整数时，最后一步与第一步的时间差必须小于或等于该值。起止步骤之间任何源事件的时间倒退（包括未命中和对方事件）都会使该跨度不能满足时间窗口；可从倒退事件处重新开始新链。
- 同一唯一键有多条合法链时，先选结束 index 最小的；若结束相同，选开始 index 最大的；仍相同则选完整 index 元组字典序最小的。这个规则让结果稳定且可复查。
- 第 5 步仍要用选定的真实比赛验证区域定义，特别是 pass/carry/shot 的起终点与边界。若样本与上述坐标语义矛盾，先修订契约和测试，不让模型继续把“右路”映射到错误区域。

### 3.3 搜索结果与 AI 边界

SearchResult 至少包含数据版本、上述唯一键、命中的事件 UUID/index、各步满足条件的理由、起止时间、两步间事件的 index 范围。结果列表按比赛 ID、period、开始 index、球队 ID 排序；空结果是空列表，并附已搜索比赛数。

模型只输出候选查询 JSON，不直接给比赛结论。程序必须校验 JSON、字段类型、词表、球队 ID、区域与时限，校验成功后才运行搜索。界面展示“系统理解为……”并允许修改。模型失败时，手动查询仍能用。

## 4. 逐步实施

下面每一步包含具体工作、产物和进入下一步的条件。第 7 步索引与第 8～9 步图形和手动界面在第 6 步完成后可由两人并行；其余步骤遵守依赖顺序。命令是准备实现的目标接口；在对应模块写完之前，它们尚不能运行。

### 第 1 步：创建仓库和运行环境

当前状态：私有 GitHub 仓库及本地代码目录已经创建；README、.gitignore 和本计划已同步。下面从现有仓库根目录继续，不再创建同名子目录或重新初始化 Git。

1. 本机默认 python3 曾是 3.9，使用 uv 管理 Python 3.12，避免两人环境不一致。
2. 在现有仓库内初始化 Python 包、安装基础依赖，提交 pyproject.toml、uv.lock 和 .python-version。
3. 忽略 data/raw、data/processed、.env、密钥和虚拟环境。提供 .env.example，但不填真实密钥。
4. 建一个最小 CLI 和 app.py 启动页，确认包导入、测试命令与界面启动可用。

~~~bash
uv python install 3.12
uv init --package --python 3.12 --vcs none --no-readme
uv add httpx streamlit matplotlib
uv add --dev pytest
uv run python --version
uv run pytest -q
~~~

完成条件：两人各自在干净检出中执行 uv sync 后可启动空应用；锁文件在仓库内，密钥和原始大文件不在仓库内。

### 第 2 步：选择真实比赛并锁定数据版本

1. 查看 StatsBomb Open Data 的比赛列表、比赛元数据、事件 JSON 和事件字段说明。先选 5～10 场开发集，包含 match_id 3869685；该场可检查“法国队动作仍落在阿根廷官方 possession 标签下”的反例。
2. 建 dev.json 清单：上游 Git commit、competition_id、season_id、match_id、原始文件路径、每个文件的 SHA-256。下载来源 URL 必须由固定 commit 组成，不使用浮动的 master URL 作为复现依据。
3. 实现 fetch：只下载清单中的文件；设置超时和有限重试，先写临时文件，校验通过后再原子替换；检查 HTTP 错误、JSON 可解析、文件名与比赛 ID 对应、SHA-256 一致。首次确定清单时计算并冻结校验值；以后校验失败要报错，不能静默覆盖。
4. 审计每场事件数量、period、team、事件类型、possession 分布、缺失位置、起终点字段、重复 ID/index 和时间异常。把真实发现与处理规则写入 reports/data_audit.md。
5. 核对上述反例的实际 team、possession_team、possession 和 index；保存用于测试的最小来源明确的片段。

目标命令：uv run python -m football_sequence_search.cli fetch --manifest data/manifests/dev.json

完成条件：开发集能重复下载且校验值一致；两人都能指出数据的具体字段与异常，不再靠猜测制定搜索规则。

### 第 3 步：定义领域对象和数据契约

1. 实现 Match、Event、OfficialPossession 等对象。Event 的坐标可为空，原始 event UUID 必须保留；OfficialPossession 负责保存同一分组内按 index 排序的事件，但不假设它们属于同一队。
2. 定义标准时间和坐标类型；区分事件起点、pass/carry/shot 的终点。shot.end_location 若有第三维高度，二维绘图只取前两个坐标。
3. 定义异常策略：哪类记录直接报错、哪类保留但不能用于空间过滤、哪类仅从首版搜索排除。任何跳过必须计数并报告。
4. 在 docs/data_contract.md 写字段映射、取值范围、来源、空值处理、排序和分组不变量。
5. 写对象与规范化的小样本测试，尤其验证实际 team 不被 possession_team 替换。

完成条件：给定同一条原始事件，规范化结果稳定；不变量可用测试检查；没有“为了让查询成功而猜一个缺失坐标”的逻辑。

### 第 4 步：实现规范化、存储和重建

1. 实现 normalize_event，把嵌套 JSON 转成 Event。保留 raw_event_id、source_path，并在需要展示的动作上保存 outcome 等证据字段。
2. 按 manifest 建本地 SQLite：matches、events、source_files 等表；主键防止重复事件。建立便于读取官方分组的数据库索引 (match_id, period, possession, index)。
3. 实现 build 命令。每次构建先校验原始文件和数据版本；删除数据库后可完整重建；重复运行不产生重复事件。
4. 输出导入报告：输入、成功、跳过和异常的事件数，以及理由。报告总数应能与原始文件逐场对账。
5. 测试同时间不同 index、缺失 location、重复导入、错误 SHA、坏 JSON、period 5 保留但搜索排除。

目标命令：uv run python -m football_sequence_search.cli build --manifest data/manifests/dev.json --db data/processed/dev.sqlite

完成条件：5～10 场数据可以从零重建，数据库计数与审计相符；人为破坏文件或校验值时构建明确失败。

### 第 5 步：实现结构化查询和球场区域

1. 定义 PatternQuery、QueryStep、QueryValidator。程序统一验证所有入口，不让 UI 或 AI 绕过校验器。
2. 用选定比赛核对 StatsBomb 的执行队视角坐标、0～120 × 0～80 的边界、起点和终点的实际分布；落实第 3.2 节的三个横向区域，必要时按真实证据修订边界。
3. 将“左／右路”与上述区域的对应关系写进 UI 说明和模型词表。对方事件保留其原始执行队视角；不经坐标转换，不能将它与目标队的位置叠在同一张战术图上。
4. 对不支持的输入返回带字段名的错误，例如未知 team_id、要求成功传球但尚无 outcome 规则、要求连续控球或 22 人轨迹。
5. 写边界测试：区域临界值、起点与终点切换、缺失坐标、空时限、0 毫秒时限、错误字段与动作同义词。

完成条件：同一份输入在 CLI、UI 和模型解析后有相同的合法性结果；查询语义已写入 docs/query_contract.md。

### 第 6 步：先做正确的全量扫描检索

1. 按官方分组读取事件，再按目标队检查步骤谓词、严格 index 顺序和时间窗口。允许夹杂未匹配事件。
2. 实现 matcher 的前缀状态／动态规划，不采用“找到第一个起点就向后贪心”的方法。每个前缀状态保留足以满足时间窗口和选链规则的最佳起点与事件链；处理当前事件时倒序更新步骤，防止同一事件复用。
3. 实现 scan_search：每次检查所有可搜索分组，产出 SearchResult 和证据。它是后续性能比较的基线。
4. 另写一份只在极小样本上使用的独立穷举 reference_search：枚举候选事件组合、逐项核对契约，不复用生产 matcher 的关键代码。
5. 人工标注 5～8 个真实正反例，并加入合成边界测试。重点测跨 match/period/possession、team 与 possession_team 不同、时间刚好等于阈值或多 1 毫秒、多个起点只后者有效、缺失坐标、一步／五步、同分组双方动作。

目标命令：uv run python -m football_sequence_search.cli search --engine scan --query examples/query.json --db data/processed/dev.sqlite

完成条件：扫描结果与人工标注、独立穷举一致；把 team 检查故意换成 possession_team 时，测试确实失败。

### 第 7 步：建立倒排索引和精确验证

1. 将索引单位设为 (match_id, period, possession, target_team_id)。posting 记录哪些单位包含某实际队执行的动作；对空间条件再记录 action、zone、point 的组合。
2. 查询时按各步取得 posting，pass_or_carry 取对应集合并集，再求交集缩小候选。无区域条件使用动作级 posting。重复步骤的次数和顺序不能靠集合判断，必须交给第 6 步的 matcher。
3. 只对候选单位运行同一套精确验证器。索引不能漏掉任何可能命中的单位；它只负责缩小搜索范围。
4. 对全部标注查询和随机生成的合法小查询，比较 scan、index、独立参照的结果键和证据链。不是只比较命中数量。
5. 在相同机器、同一数据版本和同一查询集上记录构建耗时、索引大小、候选单位比例、查询延迟和内存；分别测常见、稀有、带区域、不带区域的查询。扫描和索引使用相同的数据加载方式，冷查询与热查询分开报告；低选择性查询可能没有加速，也如实记录。

目标命令：uv run python -m football_sequence_search.cli search --engine index --query examples/query.json --db data/processed/dev.sqlite

完成条件：索引与扫描结果完全一致；构造“某类 posting 漏建”的错误时测试会失败；reports/benchmark.md 能解释测量方式与结果。

### 第 8 步：画静态二维球场图

1. 绘制与源数据坐标一致的球场边界；把上游坐标转换为屏幕坐标的规则单独封装，并用边界点测试。
2. 对 pass/carry 画已记录起点、终点和箭头；shot 画发生点，有可信二维终点时才画箭头。每个匹配步骤加编号、颜色和图例。
3. 不把相邻事件起点之间的空白连成“真实跑动轨迹”。若显示相邻动作的阅读顺序，用与动作箭头明显不同的虚线并标注“顺序连接，非实际运动路径”。
4. 缺失或越界位置时在事件证据中保留该动作，并在图旁提示；不补点或静默夹取到球场边缘。对方动作先放在时间线；只有实现并验证双方坐标转换后才允许叠画。
5. 用至少三条真实结果检查图：两步命中、夹有对方动作、缺失坐标；另用坐标边界和纵横比例测试防止球场颠倒。

完成条件：二维图中的每个点和实线箭头都能追到原始事件字段，图例清楚说明示意图的边界。

### 第 8 步补充：事件动画回放（已完成）

1. 规范化和数据库保存原始动作 duration 与 Pass 的预期接球者；schema 升为 2，旧库重新 build，不改变检索选链规则。
2. `build_replay(SearchResult)` 将完整事件跨度按原始 index 转为动作、观测提示或明确跳切；保留所有原始事件 ID、时间与 outcome。
3. SVG 播放器对 Pass／Shot 移动球，对 Carry 同时移动人和球；球员颜色由 ID 固定，旧位置淡化。预期接球者本身不能证明成功接球。
4. 提供播放／暂停、重播、上一／下一事件、点击事件、拖动和三档倍速；切换结果时清理旧播放器。
5. 最初的 Streamlit 示例页提供三条真实示例；第 9 步已将其替换为完整手动查询界面，任意选中的结果均可回放。CLI 仍可将搜索结果导出为独立 HTML＋JSON，已提交的三条示例保留用于复核。
6. 对正常五步、含对手动作和单次射门进行验证；缺失／越界、0 时长、时间倒退、重叠、跳转和结果切换都有对应检查。详见 `docs/replay_contract.md` 和 `reports/replay_validation.md`。

### 第 9 步：先做无需模型的完整 UI（已完成）

1. Streamlit 保留现有深色球场背景、卡片和全英文界面，用手动查询面板替换固定示例列表。初次打开默认选择日期最新的一场比赛，但不自动检索；用户必须点击 **Search sequences**。
2. 每次只搜索所选的一场比赛。球队选项仅包含该场双方和 **Either team**；后者分别检查实际执行队，不能将双方动作拼成同一条链。数据集卡片显示全部已导入场数，结果区域单独显示本次检索的单场范围。
3. 支持 1～5 个步骤，动作包括 Pass、Carry、Shot 和 Pass or carry；每步可选 Any location／Left channel／Center channel／Right channel，并选择检查 Start 或 End。Any location 会规范化为 `zone=null, point=null`。帮助说明执行队坐标视角、区域边界、Pass 包括未完成传球，以及官方分组不等于持续控球。
4. 时间限制以秒输入，提交时转换为整数毫秒。0 是合法的零秒限制；取消 **Limit sequence duration** 表示 `max_duration_ms=null`。限制计算第一步和最后一步的事件开始时间差，不是动画播放时长。初始草稿是 Pass → Carry → Shot、15 秒，提交后才通过共享 `validate_query` 校验并检索。
5. 结果区域显示已提交条件和结构化 JSON、命中数、已搜索官方分组数、单场覆盖、period 分布及全部结果表。多条结果可逐条选择，显示 period、时间、目标队、动作摘要和官方分组号。0 命中保留真实检索范围与全零统计，不展示上一轮播放器或下载入口。
6. 所选结果展示事件动画回放，以及匹配步骤、原始 UUID/index、条件命中理由、起终点和 outcome。完整区间证据保留所有实际队伍的事件，包括对手动作。可展开静态二维图并下载 PNG，也可导出独立回放 HTML 或包含比赛范围、已提交查询、统计、源结果、回放及图形证据的 JSON。
7. `SearchWorkspace` 将比赛范围与 `PatternQuery` 分开，按完整官方分组构造单场索引，复用既有精确验证器与结果格式，不修改 CLI 的跨数据库检索语义。索引按比赛延迟构造并复用，保留原分组内所有事件；单个官方分组／目标队仍至多返回一条规范证据链。
8. 已提交结果和表单草稿分离：编辑草稿不会重命名旧结果，重新提交才替换查询。切换比赛、步骤数或时间限制开关会清空旧结果、所选条目和静态图状态；数据库路径或文件身份变化会使缓存快照及活动结果失效。静态图缓存 PNG 字节，动画按结果身份切换。
9. `tests/test_workspace.py` 覆盖比赛范围、与原检索结果的完整证据等价、对手事件保留、统计和索引复用；`tests/test_app.py` 用合成比赛覆盖显式提交、多结果切换、起终点区域、0／无时限、旧结果清除和数据库缺失。这些自动化用例与浏览器中的真实回放演示分开记录，不用测试名称代替实测结果。

目标命令：uv run streamlit run app.py

默认数据库为 `data/processed/dev.sqlite`；可通过 `FOOTBALL_DATABASE` 指向另一个兼容数据库。缺失数据库时界面显示重建说明，不创建空库。

完成范围：无需模型 API key，用户可以从手动条件完成“搜索 → 选结果 → 看证据 → 看二维图／回放 → 看统计／导出”的闭环。自然语言输入留给第 10 步。真实数据演示应检查正常命中、0 命中、官方 possession 内双方事件混合三条路径，并保留实际事件 ID；具体测试运行和浏览器结果以相应记录为准。

### 第 10 步：接入自然语言解析（已实现，模拟响应验证通过）

1. 设计 ModelClient 接口，供应商实现只接受可用球队、动作与区域词表、JSON 格式和拒绝规则；不把全量比赛事件发送给模型。
2. 提示词要求模型只返回候选查询或“无法表达／需要澄清”的状态。解析器先检查 JSON/schema，再调用与手动入口相同的 QueryValidator。
3. UI 展示原问题、解析结果和可编辑条件；用户确认或修改条件后才检索。解析失败、超时、无 key 时给出原因并保留手动入口。
4. 为常见球队名称建立受控的 name→ID 映射；对重名、别名和未知球队给出澄清，不让模型自由猜 ID。
5. 普通 pytest 只用模拟模型响应，覆盖合法输出、无效 JSON、幻觉球队、未知区域、超时及拒绝输入。实时调用不进入默认测试。

实测结果：在开发样本中，阿根廷对法国的两步查询返回 10 个回合，波兰对阿根廷的五步查询返回 15 个回合。两组模拟响应产生的条件、结果顺序和完整事件证据均与手动查询一致。实际模型质量留到第 11 步验证。[离线试用与本地密钥配置](../README.md#ask-a-question-about-a-match)

### 第 11 步：分别评估检索、AI 和规模

1. 检索：保存人工标注的真实片段及正反条件；报告 scan/index/reference 一致性、发现的错误和修复。故意注入至少三种合理错误，确认测试能抓住：用 possession_team 代替 team、忽略时间、只选第一个起点。
2. AI：准备约 60～100 条人工标注问题，建议 50 条开发集、30 条冻结保留集。覆盖正常问法、同义表达、数字边界、模糊输入和不可支持的概念。开发集用于改提示词；保留集只做最终评估。
3. AI 指标：JSON 有效率、字段级正确率、整条查询准确率、正确拒绝／澄清率、少量问题重复调用的一致性、延迟和实际调用成本。用户修改后的查询不能算模型原始输出正确。实时评估只由显式命令启动，先确认模型、请求上限和费用上限；普通测试不产生付费请求。
4. 扩量：先 50～100 场验证全流程，再尝试 300～500 场做规模实验；实际场数取决于公开数据覆盖和机器资源，报告真实数量。每个规模重跑构建、检索一致性抽样与性能测试。
5. 性能：分别量取数据导入时间、索引构建时间、峰值内存、候选比例、扫描和索引的 p50/p95 查询延迟；记录机器、数据版本、查询集、重复次数与冷／热状态。不要预填“加速多少倍”。
6. 数据覆盖：统计比赛、赛事、球队和缺失值；任何球队比较都显示导入比赛数，不能把公开样本当作完整联赛。

完成条件：reports/data_audit.md、benchmark.md、ai_eval.md 含有实测数字、样本范围、复现方法和失败案例。结果若不理想，先解释原因再改设计。

### 第 12 步：冷启动复现和最终集成

1. README 写明环境、数据来源与使用说明、固定版本清单、下载、构建、测试、启动 UI、配置模型 key、无 key 运行、重跑评估和已知限制。
2. 删除本地数据库和缓存，在干净检出中按 README 从头执行。另一位开发者操作，原负责人只记录文档缺口。
3. 运行完整测试，再用三条真实查询检查手动输入、自然语言输入、证据、二维图和统计；保留能复核的命中事件 ID。
4. 检查源码里没有绝对机器路径、硬编码密钥、只在一台机器可用的缓存或未声明的手动准备步骤。
5. 检查数据下载失败、模型失败、非法查询和 0 命中时应用仍给出明确状态，不崩溃或编造结果。

~~~bash
uv sync
uv run python -m football_sequence_search.cli fetch --manifest data/manifests/dev.json
uv run python -m football_sequence_search.cli build --manifest data/manifests/dev.json --db data/processed/dev.sqlite
uv run pytest -q
uv run streamlit run app.py
~~~

完成条件：第二个人按文档在新环境独立完成全部命令；手动核心流程在没有 API key 的情况下可用，自然语言流程在配置 key 后可用。

## 5. 两人如何并行但保持可集成

| 阶段 | 成员 A | 成员 B | 共同检查 |
|---|---|---|---|
| 第 1～3 步 | 数据清点、来源版本、Event 模型 | 查询草案、真实问题样例、区域语义核查 | 固定 Event、PatternQuery、SearchResult 接口 |
| 第 4～7 步 | 导入、SQLite、扫描和索引 | 查询校验、独立穷举、人工标注与对照测试 | 每次合并跑完整测试；核查真实反例 |
| 第 8～10 步 | 检索接口、缓存和性能支持 | 二维图、UI、模型适配器 | 一起走通无模型和有模型流程 |
| 第 11～12 步 | 扩量、性能与数据报告 | AI 评估、UI 修复与使用说明 | 互换机器做冷启动复现 |

并行前先用样例 JSON 约定接口和异常格式；每完成一段纵向闭环就合并。另一人的模块尚未完成时用固定测试数据或假实现开发，不让未完成模块的细节渗入接口。

## 6. 必做测试清单

- 数据：文件版本与 SHA-256、坏 JSON、重复导入、缺失坐标、同 timestamp 不同 index、team 与 possession_team 不同、period 5。
- 查询：未知字段、错误类型、1／5 步边界、空步骤、区域边界、起点／终点区别、无时限／0 毫秒时限、无效球队。
- 匹配：不跨 match／period／possession；同一队实际执行；允许中间对方事件；不复用事件；时间等于阈值与超出 1 毫秒；后续起点才合法；同唯一键多条合法链的确定性选择。
- 索引：scan/index/reference 比较完整证据链；pass_or_carry 并集；重复动作不误判；posting 缺失会被检测。
- 二维图：边界坐标与纵横比；只绘源数据存在的位置；缺失位置不伪造箭头。
- 手动界面：单场范围与该场球队；显式提交；1～5 步与起终点区域；0／无时限；多结果选择；草稿与已提交查询分离；切换范围、表单结构或数据库后清除旧结果；空结果和缺失数据库。
- AI：合法解析、无效 JSON、字段幻觉、未知球队、超时、拒绝不支持的战术概念；手动入口持续可用。
- 集成：下载→构建→查询→打开详情→画图→统计；0 命中和错误状态也完整运行。

## 7. 推荐实施顺序与风险控制

最早可演示的版本应是：5～10 场真实比赛 + 手动结构化查询 + 全量扫描 + 证据列表 + 静态二维图。第 6 步完成后，A 可以做索引，B 同时做图和手动 UI；演示时先使用扫描检索。确认这个闭环正确后，再将索引切为默认检索方式，随后接入自然语言 API 和扩量。

优先处理的技术风险：官方 possession 与实际队伍不一致；“右路”坐标语义；多个候选起点导致漏检；图形暗示不存在的连续轨迹；模型返回格式正确但语义错误；大数据量下索引内存和启动时间。每个风险都在上述步骤中有对应的测试或测量。

技术资料：[StatsBomb Open Data](https://github.com/hudl/open-data)、[StatsBomb 坐标讨论](https://github.com/hudl/open-data/issues/7)、[StatsBomb 绘图与坐标说明](https://blogarchive.statsbomb.com/articles/soccer/doing-more-with-statsbomb-data-in-r/)、[uv 项目管理](https://docs.astral.sh/uv/guides/projects/)、[Streamlit 多页面应用](https://docs.streamlit.io/develop/concepts/multipage-apps/overview)。
