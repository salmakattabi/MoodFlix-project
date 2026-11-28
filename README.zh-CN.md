# MoodFlix

[English](README.md)

## 项目简介

MoodFlix 根据演示用户所在城市的天气，或用户描述的心情，推荐电影和可以去的城市。

## 本机启动

打开 Docker Desktop，在本目录运行以下命令。首次启动或修改镜像后加上 `--build`。运行 `docker compose stop` 可以停止服务并保留数据。

```bash
docker compose up -d
```

[推荐网页](http://localhost:8090) · [Airflow](http://localhost:8084) · [Mongo Express](http://localhost:8082)

## 首次配置

在本目录创建本地 `.env`。下表按服务列出配置项。写进连接 URI 的密码请使用 URL 安全字符，或在拼接 URI 时进行百分号编码。

| 用途 | 变量 |
|---|---|
| MongoDB | `MONGO_USER`, `MONGO_PASSWORD`, `WEB_USER`, `WEB_PASSWORD` |
| PostgreSQL | `MOVIES_PGDATABASE`, `MOVIES_PGUSER`, `MOVIES_PGPASSWORD` |
| Warehouse | `WAREHOUSE_DB`, `WAREHOUSE_USER`, `WAREHOUSE_PASSWORD`, `WAREHOUSE_URI` |
| Airflow | `AIRFLOW_DB_USER`, `AIRFLOW_DB_PASSWORD`, `AIRFLOW_DB_NAME`, `TOP_N_CITIES` |
| LLM | `LLM_MODEL`, `LLM_BASE_URL`, `LLM_API_KEY` |

仓库账号与 PostgreSQL 配置一致，URI 指向 `movies-postgres:5432`。在 `movie_data/tmdb/.env` 设置 `TMDB_READ_ACCESS_TOKEN`。两个 `.env` 都仅保存在本机。

## 初始化空仓库

等 PostgreSQL 就绪后，把随项目附带的快照恢复到还没有 `bronze.movies` 的数据库。快照有 12,085 部带标签电影，包括 `UNKNOWN`。随后在 Airflow 中启用并手动触发一次 `lyonflix_daily`，采集当前城市和天气、导入当日电影批次，并由 dbt 构建数仓。

```bash
docker compose up -d movies-postgres
docker compose exec -T movies-postgres sh -ec '
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "CREATE SCHEMA IF NOT EXISTS bronze"
  pg_restore --single-transaction --no-owner --no-privileges -U "$POSTGRES_USER" -d "$POSTGRES_DB"
' < movie_data/bronze_movies.dump
```

## 数据管道与模型

Airflow 每天 06:00 UTC 运行。API Géo 默认采集法国本土人口最多的 300 个城市，Open-Meteo 随后提供每个城市八天的天气数据。电影分支并行从 TMDB 获取上一 UTC 日上映的电影，打标后写入 MongoDB，再加载到 PostgreSQL。两路完成后，dbt 构建 Silver 和 Gold 并运行数据测试。手动触发可用 `{"release_date":"2026-10-04"}` 指定电影日期。历史缺口需单独补跑。

```mermaid
flowchart LR
    Cities --> Weather --> dbt
    Cities --> Events --> dbt
    Movies --> MongoDB --> Bronze --> dbt
    dbt --> Silver
    dbt --> Gold
```

[星型图](docs/diagrams/moodflix_star_schema_2026-11-26.jpg) · [Airflow 依赖图](docs/diagrams/lyonflix_daily.dot)

## 体验推荐

选择演示用户后，可以跟随城市天气心情、选择相反心情，或输入一句话描述感受。第三种模式会将输入发给已配置的 LLM，识别为 `JOYFUL`、`CALM`、`TENSE`、`MELANCHOLIC` 或 `UNKNOWN`。识别出明确心情后，最多推荐三部电影和一个其他城市。每个推荐项按请求 ID 写入 `gold.fact_recommendation`。

## 项目目录

`dags/` 调度与采集，`dbt/` 数仓模型和测试，`web/` 网页和 API，`movie_data/` 数据与 TMDB 代码，`docker/airflow/` 运行镜像，`docs/` 作业要求和图表。

[项目交接记录](PROJECT_STATUS.md) · [Project 2 要求](docs/assignment/project2-insa.pdf)

总 DAG 也会为选定城市采集 OpenAgenda 活动。dbt 将尚未结束的线下活动整理到 `gold.city_events_upcoming`。默认采集未来 14 天内开始或正在进行的活动，可用 Airflow 变量 `events_horizon_days` 调整。
