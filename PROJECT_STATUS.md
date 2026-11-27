# MoodFlix 项目交接记录

更新于 2026-11-26。项目目标是根据用户心情或所在城市当天的天气心情推荐电影，并可建议目的地及当地活动。电影和目的地通过目标心情匹配。三名组员分别负责 movies、weather、citys，在各自电脑上开发，最后在一台电脑上集成。本聊天核验的是电影分支，其他组员的本地进度待合并时确认。

## 已完成与验证

- 电影 DAG 在 dags/lyonflix_movies.py。按上映日从 TMDB 采集，给新电影打标签，写入 MongoDB，再将有效标签的记录写入 PostgreSQL 的 bronze.movies。tmdb_id 是主键，标签保存在 source_document 的 mood 字段中。
- 电影心情标签为 joyful、calm、tense、melancholic、unknown。label_movies.py 使用电影类型和剧情给电影打标。用户自由文本识别是另一项尚待实现的功能。
- 本次实查的 MongoDB 有 145,749 部电影，133,664 部未标注。PostgreSQL 有 12,085 部，两个库的标签计数一致：joyful 2,616、calm 361、tense 3,054、melancholic 1,205、unknown 4,849。若只用明确心情，候选为 7,236 部。团队希望控制规模，可直接使用 Bronze 子集；本次没有删除数据。
- 已简化电影代码并将注释改为英文。7 项离线测试、Python 和 Shell 语法检查、Compose 配置检查均通过。另用真实 MongoDB/PostgreSQL 临时库，直接调用四个 DAG 任务两遍：首次写入成功，同日重跑新增 0 条。该测试使用模拟 TMDB 响应，未验证实时 LLM、实时 API 或 Airflow 调度器。
- compose.yml 配置 MongoDB；compose.movies-airflow.yml 配置电影 Airflow 和 PostgreSQL。Docker 数据卷不会随 YAML 一起迁移。切到总电脑时要迁移所需历史数据；电影 DAG 的调度起始日为 2026-10-01。

## 设计与尚待决定的事项

- 共用一个 PostgreSQL 数据库 lyonflix。Airflow/Python 写 bronze，dbt 管理 gold；Silver 按作业原文可选。MongoDB 是电影源库。
- 星型图在 [moodflix_star_schema_single_fact.html](moodflix_star_schema_single_fact.html)。设计有 dim_movie、dim_city_mood、dim_mood、dim_user、dim_reco_mode、dim_event、dim_date 和 fact_recommendation。事实粒度为一次请求中的一部推荐电影，由 request_id 与 rank_position 联合标识。当前城市和目的地两次引用城市日期维度，用户心情和目标心情两次引用心情维度。
- 讨论中的三个模式为 Follow the city mood、Go against the city mood、Follow your heart。前两项查当天城市天气心情，反向模式查 opposite_mood_code；第三项拟让 LLM 将用户文字转为共用标签。原设计另有反向用户心情模式，最终取舍待团队决定。简易前端是可选演示，不属于老师列出的最低交付。

## 下一步

1. 电影组可独立写 dbt 的 gold.dim_movie：tmdb_id 映射到 movie_key，保留 title、genres，从 source_document->>'mood' 提取 movie_mood_code。添加电影键唯一、非空测试。此前只完成 Bronze，不能将 Gold 视为已交付。
2. 团队统一城市标识、日期粒度和心情编码，确认天气、活动的实际字段。在总电脑接入各分支。只需共用一套仓库，Airflow 可以协调多条 DAG。
3. 确定推荐请求来源和排序规则。可先用固定示例请求跑三种模式并保存结果，再用 dbt 生成事实表。观看、到访和评分需要反馈来源。生成维度表本身不会产生推荐记录。
4. 用 dbt 声明模型依赖并补齐 Gold。将 dbt build 接到 Airflow 入库之后。验证空库初始化、三路汇合、同日重跑、事实表关联和按请求查询推荐结果。
5. 对照[老师的 Project 2 文档](project2-insa.pdf)验收：至少两个数据源、参数化采集、管道内质量检查、幂等重跑；Gold 至少一个事实模型、三个维度模型、一个测试和一份 YAML 文档。提交 GitHub 完整代码和 README，含运行说明、Airflow/dbt DAG 图及 Project 1 分析 SQL 的实际结果。报告最多五页，写明相对 Project 1 的改动、每名成员的贡献比例和 LLM 聊天链接。[Project 1 要求](project1-lyon.pdf)

## 2026-11-27 带标签数据交接

movie_data/bronze_movies.dump 已在 PostgreSQL 16 临时空库验证恢复，共 12,085 部，含 4,849 部 unknown。组员可直接用该快照初始化 bronze.movies。

2026-11-27 新约定：直接运行 label_movies.py，从 MongoDB 按上映日期降序、同日 TMDB ID 升序选 2016–2026 年最新 12,000 部并补齐标签。本规则用于历史批处理，已有 GitHub 快照和每日 DAG 有各自的范围。
