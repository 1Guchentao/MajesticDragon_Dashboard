import os
import datetime as dt
import pandas as pd
import plotly.express as px
import streamlit as st
from dotenv import load_dotenv

from sqlalchemy import create_engine, text
from pymongo import MongoClient

load_dotenv()

# Postgres schema helper
# MODIFIED: Changed default schema to 'public' which is standard for PostgreSQL
PG_SCHEMA = os.getenv("PG_SCHEMA", "public")
def qualify(sql: str) -> str:
    # 关键修改 1: 将 {S}. 替换为 "public". 以正确处理带引号的表名
    return sql.replace("{S}.", f'"{PG_SCHEMA}".')

# CONFIG: Postgres and Mongo Queries
CONFIG = {
    "postgres": {
        "enabled": True,
        "uri": os.getenv("PG_URI", "postgresql+psycopg2://postgres:password@localhost:5432/personalized_learning_db"),
        "queries": {
            # --- 关键修改 2: 所有 SQL 查询中的表名都已添加双引号 ---

            # User 1: INSTRUCTOR
            "Instructor: View students in a course (Table)": {
                "sql": """
                    SELECT s.student_id, s.name, s.email
                    FROM {S}."Student" s
                    JOIN {S}."Enrollment" e ON s.student_id = e.student_id
                    WHERE e.course_id = :course_id
                    ORDER BY s.name;
                """,
                "chart": {"type": "table"},
                "tags": ["instructor"],
                "params": ["course_id"]
            },
            "Instructor: View score distribution for a course (Bar Chart)": {
                "sql": """
                    SELECT g.score, COUNT(s.student_id) AS number_of_students
                    FROM {S}."Grade" g
                    JOIN {S}."Submission" sub ON g.submission_id = sub.submission_id
                    JOIN {S}."Enrollment" e ON sub.enrollment_id = e.enrollment_id
                    JOIN {S}."Student" s ON e.student_id = s.student_id
                    WHERE e.course_id = :course_id
                    GROUP BY g.score
                    ORDER BY g.score;
                """,
                "chart": {"type": "bar", "x": "score", "y": "number_of_students"},
                "tags": ["instructor"],
                "params": ["course_id"]
            },
            "Instructor: Identify students with scores below a threshold (Table)": {
                "sql": """
                    SELECT s.name AS student_name, c.title AS course_title, g.score
                    FROM {S}."Student" s
                    JOIN {S}."Enrollment" e ON s.student_id = e.student_id
                    JOIN {S}."Course" c ON e.course_id = c.course_id
                    JOIN {S}."Submission" sub ON e.enrollment_id = sub.enrollment_id
                    JOIN {S}."Grade" g ON sub.submission_id = g.submission_id
                    WHERE e.course_id = :course_id AND g.score < :score_threshold
                    ORDER BY g.score;
                """,
                "chart": {"type": "table"},
                "tags": ["instructor"],
                "params": ["course_id", "score_threshold"]
            },

            # User 2: STUDENT
            "Student: View my enrolled courses and average grade (Table)": {
                "sql": """
                    SELECT c.title AS course_title, AVG(g.score) AS average_grade
                    FROM {S}."Enrollment" e
                    JOIN {S}."Course" c ON e.course_id = c.course_id
                    LEFT JOIN {S}."Submission" sub ON e.enrollment_id = sub.enrollment_id
                    LEFT JOIN {S}."Grade" g ON sub.submission_id = g.submission_id
                    WHERE e.student_id = :student_id
                    GROUP BY c.title;
                """,
                "chart": {"type": "table"},
                "tags": ["student"],
                "params": ["student_id"]
            },
             "Student: View my submissions for a course (Table)": {
                "sql": """
                    SELECT con.title AS assignment_title, sub.submission_time, g.score
                    FROM {S}."Submission" sub
                    JOIN {S}."Grade" g ON sub.submission_id = g.submission_id
                    JOIN {S}."Content" con ON sub.content_id = con.content_id
                    JOIN {S}."Enrollment" e ON sub.enrollment_id = e.enrollment_id
                    WHERE e.student_id = :student_id AND e.course_id = :course_id
                    ORDER BY sub.submission_time DESC;
                """,
                "chart": {"type": "table"},
                "tags": ["student"],
                "params": ["student_id", "course_id"]
            },

            # User 3: ADMIN
            "Admin: Student count per course (Bar Chart)": {
                "sql": """
                    SELECT c.title, COUNT(e.student_id) AS number_of_students
                    FROM {S}."Course" c
                    LEFT JOIN {S}."Enrollment" e ON c.course_id = e.course_id
                    GROUP BY c.title
                    ORDER BY number_of_students DESC;
                """,
                "chart": {"type": "bar", "x": "title", "y": "number_of_students"},
                "tags": ["admin"]
            },
            "Admin: List courses with no students (Table)": {
                "sql": """
                    SELECT c.course_id, c.title
                    FROM {S}."Course" c
                    LEFT JOIN {S}."Enrollment" e ON c.course_id = e.course_id
                    WHERE e.enrollment_id IS NULL;
                """,
                "chart": {"type": "table"},
                "tags": ["admin"]
            },
             "Admin: Distribution of courses by instructor (Pie Chart)": {
                "sql": """
                    SELECT i.name AS instructor_name, COUNT(c.course_id) as course_count
                    FROM {S}."Instructor" i
                    LEFT JOIN {S}."Course" c ON i.instructor_id = c.instructor_id
                    GROUP BY i.name
                    ORDER BY course_count DESC;
                """,
                "chart": {"type": "pie", "names": "instructor_name", "values": "course_count"},
                "tags": ["admin"]
            }
        }
    },

    "mongo": {
        "enabled": True,
        "uri": os.getenv("MONGO_URI", "mongodb://localhost:27017"),
        "db_name": os.getenv("MONGO_DB", "learning_analytics_db"),
        
        "queries": {
            # --- MongoDB 查询 (无需更改) ---
            "Analytics: Most frequently paused moments in a video (Bar Chart)": {
                "collection": "interaction_events",
                "aggregate": [
                    {"$match": {
                        "event_type": "video_pause",
                        "event_details.content_id": "V1"  # 示例值
                    }},
                    {"$group": {
                        "_id": "$event_details.video_timestamp_sec",
                        "pause_count": {"$sum": 1}
                    }},
                    {"$sort": {"pause_count": -1}},
                    {"$limit": 10}
                ],
                "chart": {"type": "bar", "x": "_id", "y": "pause_count"}
            },
            "Analytics: Hourly student activity in last 24h (Line Chart)": {
                "collection": "interaction_events",
                "aggregate": [
                    {"$match": {
                        "timestamp": {"$gte": dt.datetime.utcnow() - dt.timedelta(hours=24)}
                    }},
                    {"$project": {
                        "hour": {"$dateTrunc": {"date": "$timestamp", "unit": "hour"}}
                    }},
                    {"$group": {
                        "_id": "$hour",
                        "event_count": {"$sum": 1}
                    }},
                    {"$sort": {"_id": 1}}
                ],
                "chart": {"type": "line", "x": "_id", "y": "event_count"}
            },
            "Analytics: Interaction type distribution for a student (Pie Chart)": {
                "collection": "interaction_events",
                "aggregate": [
                    {"$match": {
                        "student_id": "S1" # 示例值
                    }},
                    {"$group": {
                        "_id": "$event_type",
                        "count": {"$sum": 1}
                    }},
                    {"$sort": {"count": -1}}
                ],
                "chart": {"type": "pie", "names": "_id", "values": "count"}
            }
        }
    }
}

# --- 应用程序的剩余部分 (无需更改) ---

st.set_page_config(page_title="Personalized Learning App Dashboard", layout="wide")
st.title("🎓 Personalized Learning App | Dashboard (Postgres + MongoDB)")

def metric_row(metrics: dict):
    cols = st.columns(len(metrics))
    for (k, v), c in zip(metrics.items(), cols):
        c.metric(k, v)

@st.cache_resource
def get_pg_engine(uri: str):
    return create_engine(uri, pool_pre_ping=True, future=True)

@st.cache_data(ttl=60)
def run_pg_query(_engine, sql: str, params: dict | None = None):
    with _engine.connect() as conn:
        return pd.read_sql(text(sql), conn, params=params or {})

@st.cache_resource
def get_mongo_client(uri: str):
    return MongoClient(uri)

def mongo_overview(client: MongoClient, db_name: str):
    info = client.server_info()
    db = client[db_name]
    colls = db.list_collection_names()
    stats = db.command("dbstats")
    total_docs = sum(db[c].estimated_document_count() for c in colls) if colls else 0
    return {
        "DB": db_name,
        "Collections": f"{len(colls):,}",
        "Total docs (est.)": f"{total_docs:,}",
        "Storage": f"{round(stats.get('storageSize',0)/1024/1024,1)} MB",
        "Version": info.get("version", "unknown")
    }

@st.cache_data(ttl=60)
def run_mongo_aggregate(_client, db_name: str, coll: str, stages: list):
    db = _client[db_name]
    docs = list(db[coll].aggregate(stages, allowDiskUse=True))
    return pd.json_normalize(docs) if docs else pd.DataFrame()

def render_chart(df: pd.DataFrame, spec: dict):
    if df.empty:
        st.info("No rows.")
        return
    ctype = spec.get("type", "table")
    # light datetime parsing for x axes
    for c in df.columns:
        if df[c].dtype == "object":
            try:
                df[c] = pd.to_datetime(df[c])
            except Exception:
                pass

    if ctype == "table":
        st.dataframe(df, use_container_width=True)
    elif ctype == "line":
        st.plotly_chart(px.line(df, x=spec["x"], y=spec["y"]), use_container_width=True)
    elif ctype == "bar":
        st.plotly_chart(px.bar(df, x=spec["x"], y=spec["y"]), use_container_width=True)
    elif ctype == "pie":
        st.plotly_chart(px.pie(df, names=spec["names"], values=spec["values"]), use_container_width=True)
    elif ctype == "heatmap":
        pivot = pd.pivot_table(df, index=spec["rows"], columns=spec["cols"], values=spec["values"], aggfunc="mean")
        st.plotly_chart(px.imshow(pivot, aspect="auto", origin="upper",
                                labels=dict(x=spec["cols"], y=spec["rows"], color=spec["values"])),
                                use_container_width=True)
    elif ctype == "treemap":
        st.plotly_chart(px.treemap(df, path=spec["path"], values=spec["values"]), use_container_width=True)
    else:
        st.dataframe(df, use_container_width=True)

with st.sidebar:
    st.header("Connections")
    pg_uri = st.text_input("Postgres URI", CONFIG["postgres"]["uri"])
    mongo_uri = st.text_input("Mongo URI", CONFIG["mongo"]["uri"])
    mongo_db = st.text_input("Mongo DB name", CONFIG["mongo"]["db_name"])
    st.divider()
    auto_run = st.checkbox("Auto-run on selection change", value=False, key="auto_run_global")

    st.header("Role & Parameters")
    role = st.selectbox("User role", ["student", "instructor", "admin", "all"], index=3)
    student_id = st.number_input("student_id", min_value=1, value=1, step=1)
    instructor_id = st.number_input("instructor_id", min_value=1, value=1, step=1)
    course_id = st.number_input("course_id", min_value=1, value=1, step=1)
    score_threshold = st.slider("score_threshold", 0, 100, 60)

    PARAMS_CTX = {
        "student_id": int(student_id),
        "instructor_id": int(instructor_id),
        "course_id": int(course_id),
        "score_threshold": int(score_threshold),
    }

#Postgres part of the dashboard
st.subheader("Postgres")
try:
    eng = get_pg_engine(pg_uri)
    with st.expander("Run Postgres query", expanded=True):
        def filter_queries_by_role(qdict: dict, role: str) -> dict:
            def ok(tags):
                t = [s.lower() for s in (tags or ["all"])]
                return "all" in t or role.lower() in t
            return {name: q for name, q in qdict.items() if ok(q.get("tags"))}

        pg_all = CONFIG["postgres"]["queries"]
        pg_q = filter_queries_by_role(pg_all, role)

        names = list(pg_q.keys()) or ["(no queries for this role)"]
        sel = st.selectbox("Choose a saved query", names, key="pg_sel")

        if sel in pg_q:
            q = pg_q[sel]
            sql = qualify(q["sql"])
            st.code(sql, language="sql")

            run  = auto_run or st.button("▶ Run Postgres", key="pg_run")
            if run:
                wanted = q.get("params", [])
                params = {k: PARAMS_CTX[k] for k in wanted}
                df = run_pg_query(eng, sql, params=params)
                render_chart(df, q["chart"])
        else:
            st.info("No Postgres queries tagged for this role.")
except Exception as e:
    st.error(f"Postgres error: {e}")

# Mongo panel
if CONFIG["mongo"]["enabled"]:
    st.subheader("🍃 MongoDB")
    try:
        mongo_client = get_mongo_client(mongo_uri)
        metric_row(mongo_overview(mongo_client, mongo_db))

        with st.expander("Run Mongo aggregation", expanded=True):
            mongo_query_names = list(CONFIG["mongo"]["queries"].keys())
            selm = st.selectbox("Choose a saved aggregation", mongo_query_names, key="mongo_sel")
            q = CONFIG["mongo"]["queries"][selm]
            st.write(f"**Collection:** `{q['collection']}`")
            st.code(str(q["aggregate"]), language="python")
            runm = auto_run or st.button("▶ Run Mongo", key="mongo_run")
            if runm:
                dfm = run_mongo_aggregate(mongo_client, mongo_db, q["collection"], q["aggregate"])
                render_chart(dfm, q["chart"])
    except Exception as e:
        st.error(f"Mongo error: {e}")
