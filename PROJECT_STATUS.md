# MoodFlix 项目交接记录

更新于 2026-11-27。项目目标是根据用户心情或所在城市当天的天气心情推荐电影，并可建议目的地及当地活动。电影和目的地通过目标心情匹配。三名组员分别负责 movies、weather、citys，在各自电脑上开发，最后在一台电脑上集成。本聊天核验的是电影分支，其他组员的本地进度待合并时确认。

## 已完成与验证

- 电影 DAG 在 dags/lyonflix_movies.py。按上映日从 TMDB 采集，给新电影打标签，写入 MongoDB，再将有效标签的记录写入 PostgreSQL 的 bronze.movies。tmdb_id 是主键，标签保存在 source_document 的 mood 字段中。
- 电影心情标签为 joyful、calm、tense、melancholic、unknown。label_movies.py 使用电影类型和剧情给电影打标。用户自由文本识别是另一项尚待实现的功能。
- 本次实查的 MongoDB 有 145,749 部电影，133,664 部未标注。PostgreSQL 有 12,085 部，两个库的标签计数一致：joyful 2,616、calm 361、tense 3,054、melancholic 1,205、unknown 4,849。若只用明确心情，候选为 7,236 部。团队希望控制规模，可直接使用 Bronze 子集；本次没有删除数据。
- 已简化电影代码并将注释改为英文。7 项离线测试、Python 和 Shell 语法检查、Compose 配置检查均通过。另用真实 MongoDB/PostgreSQL 临时库，直接调用四个 DAG 任务两遍：首次写入成功，同日重跑新增 0 条。该测试使用模拟 TMDB 响应，未验证实时 LLM、实时 API 或 Airflow 调度器。
- compose.yml 配置 MongoDB；compose.movies-airflow.yml 配置电影 Airflow 和 PostgreSQL。Docker 数据卷不会随 YAML 一起迁移。切到总电脑时要迁移所需历史数据；电影 DAG 的调度起始日为 2026-10-01。

## 设计与尚待决定的事项

- 共用一个 PostgreSQL 数据库 lyonflix。Airflow/Python 写 bronze，dbt 管理 gold；Silver 按作业原文可选。MongoDB 是电影源库。
- 当前设计以[最新版星型图](docs/diagrams/moodflix_star_schema_2026-11-26.jpg)为准。[旧版 HTML](docs/diagrams/archive/moodflix_star_schema_single_fact.html) 仅供历史对照。新版有五个维度：dim_date、dim_user、dim_city、dim_movie、dim_mood。事实表 fact_recommendation 每行是一项推荐，以 (request_id, item_seq) 为主键。item_type 区分电影和城市，rank_in_type 表示同类排名。电影项通过 movie_key 关联电影，城市项通过 recommended_city_key 关联目的地。具体类型编码和条件非空约束需团队确认。
- current_city_key 和 recommended_city_key 共用 dim_city；city_mood_key、user_mood_key、target_mood_key 和 recommended_city_mood_key 共用 dim_mood。天气仍用于推导城市心情，weather_group 和 reco_mode 直接记录在事实表。新版图未列独立的活动维度或活动键；活动展示如保留，需另行约定数据关系。
- 讨论中的三个模式为 Follow the city mood、Go against the city mood、Follow your heart。前两项查当天城市天气心情，反向模式查 opposite_mood_code；第三项拟让 LLM 将用户文字转为共用标签。原设计另有反向用户心情模式，最终取舍待团队决定。简易前端是可选演示，不属于老师列出的最低交付。

## 下一步

1. 新版 gold.dim_movie 有十列。movie_key 是稳定的整数仓库键，movie_id 是字符串源标识，可用 tmdb_id 转文本；movie_key 的生成方式和事实表加载需统一。title、overview 可取现有列，genres 由 Bronze JSON 数组转为约定的字符串。release_year 从 release_date 提取，decade 按整十年计算后输出文本。movie_mood_code 取 source_document 的 mood，使用 dim_mood 的编码。original_language、director 在现有采集输出和已核验的交接快照中均缺失。补电影元数据时需覆盖历史和增量；当前入库遇相同 tmdb_id 会跳过，重跑不会回填。无需为此重新打情绪标签。dbt 模型待建，需测试电影键唯一非空及电影推荐项的关联完整性。
2. 团队统一城市标识、日期粒度、心情编码及推荐项类型。合并各分支到同一仓库。
3. 确定请求来源和排序规则，保存 request_id、item_seq、item_type、rank_in_type、recommendation_count 和 match_score。点击、接受和评分（is_clicked、is_accepted、user_rating）需有反馈来源。用示例请求验证同一次请求能同时包含电影项与城市项。
4. 用 dbt 声明模型依赖并补齐 Gold。将 dbt build 接到 Airflow 入库之后。验证空库初始化、三路汇合、同日重跑、事实表关联和按请求查询推荐结果。
5. 对照[老师的 Project 2 文档](docs/assignment/project2-insa.pdf)验收：至少两个数据源、参数化采集、管道内质量检查、幂等重跑；Gold 至少一个事实模型、三个维度模型、一个测试和一份 YAML 文档。提交 GitHub 完整代码和 README，含运行说明、Airflow/dbt DAG 图及 Project 1 分析 SQL 的实际结果。报告最多五页，写明相对 Project 1 的改动、每名成员的贡献比例和 LLM 聊天链接。[Project 1 要求](docs/assignment/project1-lyon.pdf)

## 2026-11-27 带标签数据交接

movie_data/bronze_movies.dump 已在 PostgreSQL 16 临时空库验证恢复，共 12,085 部，含 4,849 部 unknown。组员可直接用该快照初始化 bronze.movies。

2026-11-27 新约定：直接运行 label_movies.py，从 MongoDB 按上映日期降序、同日 TMDB ID 升序选 2016–2026 年最新 12,000 部并补齐标签。本规则用于历史批处理，已有 GitHub 快照和每日 DAG 有各自的范围。

## 2026-11-28 天气分支本机验证

从团队仓库 main 的 8b613be 取出天气和城市模块，位于 weather/。初次验证时天气使用独立仓库 moodflix，随后已迁移至共享库（见下）。两个 DAG 均已启用，先后手动运行成功，真实 API 和 dbt 入库已验证。bronze.cities_raw 含两个逻辑采集日期（11-01、11-28），各 300 个不同城市；天气 300 条，silver.city_mood_daily 为 2,400 个城市日。Gold 已有 dim_city 301 行（含占位行）、dim_mood 5 行、dim_date 731 行。dbt 的 26 项测试、6 个模型和 1 个种子全部成功。天气心情编码为大写，与电影标签关联时须统一大小写。

## 2026-11-28 共用业务仓库

天气 Airflow（本机 8084）和 dbt 已改连 movies-postgres:5432/lyonflix。迁移的 9 个关系在切换前逐行内容校验一致，切换后两个 DAG 均成功实跑。原独立天气 PostgreSQL 容器及业务数据卷已删除；Airflow 元数据库单独保留。当前同一仓库有电影、城市天气 Bronze 和天气 Silver/Gold；电影 Gold 和最终推荐事实表仍待实现。

## 2026-11-28 电影 Gold 已完成

按最新要求，dim_movie 使用八列，省略 original_language 和 director，取代此前补采两项元数据的计划。bronze.movies 增加从原始标签生成的大写 movie_mood_code。共用天气 dbt 工程内的 gold.dim_movie 以 tmdb_id 为稳定 movie_key，同一 ID 转文本为 movie_id。实测 Bronze 和 Gold 各 12,085 部，全部可按 movie_mood_code 关联 gold.dim_mood。完整 dbt build 共 38 项通过（含模型和 seed）。原始交接快照恢复后需运行电影入库任务或 README 中的一次性 SQL，再运行 dbt。

## 2026-11-28 每日总 DAG

已启用本机 8084 的 lyonflix_daily，每天 06:00 UTC 同时启动城市与电影分支，城市成功后获取天气，天气和电影 Bronze 均成功后再运行共享 dbt build。电影默认采集上一 UTC 日上映的影片。原电影入口仅供手动重放。总 DAG 禁用历史追赶，10 月 5 日至 11 月 26 日尚未连续补采。2026-11-28 的实际 scheduled run 全部 14 项成功，Gold 和 Bronze 电影各 12,118 部，11 月 27 日上映的有 18 部；城市天气 2,400 个城市日。Docker、MongoDB、共享 PostgreSQL 和总调度器需保持运行。源代码见 dags/lyonflix_daily.py，实际依赖图见 docs/diagrams/lyonflix_daily.dot。

## 2026-11-28 用户维度

gold.dim_user 已在共享库建成，按最新图保留六列。当前来源是 dbt 的 demo_users.csv，三名虚构演示用户使用固定 user_id 和 user_key。已连续两次运行 dbt build --select +dim_user，六个执行项均成功。每日总 DAG 中的完整 dbt build 会刷新它。用户选择、注册和推荐请求的前后端逻辑尚未实现；fact_recommendation 仍待团队确认后添加。

## 2026-11-28 推荐事实表已完成

共享 dbt 工程已创建 gold.fact_recommendation，按最新图保存每次请求中的每个推荐项，以 (request_id, item_seq) 唯一标识。使用三条明确标为演示的请求，从真实 Gold 电影和城市天气数据选取心情匹配项。实际生成 9 条电影项和 3 条城市项，三种模式均覆盖。示例用户心情直接提供标签，没有调用用户文本 LLM。反馈为 NULL。两次完整 dbt build 各 59 项成功，12 行内容校验一致。每日总 DAG 的共享 dbt build 包含该模型；前端实时请求和反馈采集尚未实现。

## 本机交互演示

网页 http://localhost:8090 已接入三个演示用户和三种推荐模式。前两种根据仓库最新天气采集日计算；第三种由后端调用项目 LLM，将用户文字识别为五种 mood code，UNKNOWN 时提示补充。实际推荐复用 dbt 的排序 SQL 并写入 gold.fact_recommendation。已用真实 API 和数据库测试三种模式。

## 统一启动入口

已在 lyonFlix/compose.yml 中统一管理六个服务。在配置好的电脑上，从 lyonFlix 目录运行 docker compose up -d 即可启动 MongoDB、Mongo Express、共享 PostgreSQL、Airflow 元数据库、每日调度及网页。网页 8090，Airflow 8084。切换后沿用原数据卷，核验电影 12,118 行、推荐项 28 行、三个演示用户和调度器健康状态。旧 weather/compose.weather.yml 作为兼容入口。

## 当前目录布局

统一入口为 compose.yml。dags/ 包含每日 DAG、采集任务组和手动电影回放 DAG；dbt/ 包含全部共享数仓模型；web/ 是本机网页；docker/airflow/ 是运行镜像；movie_data/ 保留电影数据、备份和 TMDB 采集代码。docs/ 存放课程要求、星型图和天气说明。旧独立 Compose 已退出使用。

## OpenAgenda 活动集成

GitHub main 的 37e1aee 活动代码已合入本机总 DAG。城市入库后并行采天气和活动，三路采集结束后统一运行 dbt。完整实跑 event_merge_verify_20261128 的 19 个任务全部成功。活动 Bronze 5,142 行、Silver 4,984 行、Gold 3,822 行，电影 Gold 12,118 部，既有推荐事实 28 条。
