"""
运维监控大屏 — FastAPI 数据服务
启动: uvicorn server:app --host 0.0.0.0 --port 8765
"""
import json
import math
import sys
from pathlib import Path

import pandas as pd
import numpy as np
from fastapi import FastAPI, Query
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

# 确保可以导入上级目录的 db_config
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from db_config import get_engine

app = FastAPI(title="运维监控大屏数据服务")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

DATA: dict = {}
_ENGINE = None


def _get_engine():
    """惰性创建数据库引擎（避免 import 时就连接）。"""
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = get_engine()
    return _ENGINE


@app.on_event("startup")
def load_data():
    """启动时一次性从 MySQL 加载所有数据到内存"""
    global DATA
    engine = _get_engine()

    DATA["pref_wide"] = pd.read_sql(
        "SELECT * FROM pref_wide", engine, parse_dates=["hour_bucket"]
    )
    DATA["disk_wide"] = pd.read_sql(
        "SELECT * FROM disk_wide", engine, parse_dates=["hour_bucket"]
    )
    DATA["host_profile"] = pd.read_sql("SELECT * FROM host_profile", engine)
    DATA["alert_summary"] = pd.read_sql("SELECT * FROM alert_summary", engine)
    DATA["pref_anomalies"] = pd.read_sql(
        "SELECT * FROM pref_anomalies", engine, parse_dates=["hour_bucket"]
    )
    DATA["disk_anomalies"] = pd.read_sql(
        "SELECT * FROM disk_anomalies", engine, parse_dates=["hour_bucket"]
    )
    DATA["pref_daily"] = pd.read_sql(
        "SELECT * FROM pref_daily", engine, parse_dates=["day_bucket"]
    )
    DATA["disk_daily"] = pd.read_sql(
        "SELECT * FROM disk_daily", engine, parse_dates=["day_bucket"]
    )
    DATA["pref_host_summary"] = pd.read_sql(
        "SELECT * FROM pref_host_summary", engine
    )
    DATA["disk_host_summary"] = pd.read_sql(
        "SELECT * FROM disk_host_summary", engine
    )

    # 预计算：主机列表、时间范围
    pw = DATA["pref_wide"]
    DATA["_host_ids"] = sorted(pw["hostid"].unique().tolist())
    DATA["_time_min"] = pw["hour_bucket"].min()
    DATA["_time_max"] = pw["hour_bucket"].max()

    print(f"[OK] All data loaded from MySQL — {len(DATA['_host_ids'])} hosts, time range {DATA['_time_min']} ~ {DATA['_time_max']}")


def _nan_to_none(obj):
    """递归将 NaN/NaT 转为 None，保证 JSON 可序列化"""
    if isinstance(obj, dict):
        return {k: _nan_to_none(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_nan_to_none(v) for v in obj]
    if isinstance(obj, float) and math.isnan(obj):
        return None
    if isinstance(obj, float) and math.isinf(obj):
        return None
    if pd.isna(obj):
        return None
    return obj


def _safe_json(df: pd.DataFrame) -> str:
    """DataFrame → JSON，自动处理 NaN"""
    return df.to_json(orient="records", date_format="iso", force_ascii=False)


# ---------- 预计算指标名映射 ----------

PREF_METRICS = [
    "cpu_idle", "cpu_sys", "cpu_usage", "cpu_user", "cpu_wait",
    "load1", "load5", "load15",
    "mem_buff", "mem_cache", "mem_free", "mem_swap", "mem_used",
    "net_in", "net_out", "net_pktin", "net_pktout",
    "proc_block", "proc_run", "proc_total",
]

DISK_DEVICES = ["sda", "sdb", "sdc", "sdd", "sde"]
DISK_SUB_METRICS = ["avgrq", "await", "read", "rqm", "svctm", "util", "write"]
DISK_METRICS = [f"{d}_{m}" for d in DISK_DEVICES for m in DISK_SUB_METRICS]


# =====================================================================
#  API 路由
# =====================================================================

@app.get("/api/overview")
def api_overview():
    """全局 KPI 概览"""
    hp = DATA["host_profile"]
    al = DATA["alert_summary"]

    total_hosts = int(hp["hostid"].nunique())
    alert_count = int((al["anomaly_count"] > 0).sum()) if len(al) > 0 else 0  # 有告警的主机数

    avg_cpu = round(float(hp["avg_cpu_usage"].mean()), 1)
    avg_mem = round(float(hp["avg_mem_used"].mean()), 1)
    # 估算内存使用率：avg_mem_used / (avg_mem_used + avg_mem_free) * 100
    mem_used_mean = hp["avg_mem_used"].mean()
    mem_free_mean = hp["avg_mem_free"].mean()
    avg_mem_pct = round(mem_used_mean / (mem_used_mean + mem_free_mean) * 100, 1) if (mem_used_mean + mem_free_mean) > 0 else 0.0

    # 磁盘利用率取所有 util 指标均值
    disk_util_cols = [c for c in hp.columns if c.startswith("avg_") and c.endswith("_util")]
    avg_disk_util = round(float(hp[disk_util_cols].mean().mean()), 1) if disk_util_cols else 0.0

    total_net = round(float(hp["avg_net_in"].sum()), 1)

    health = round(float(hp["health_score"].mean()), 1) if "health_score" in hp.columns else 0.0

    t_min = str(DATA["_time_min"]).replace(" ", " ")
    t_max = str(DATA["_time_max"]).replace(" ", " ")

    return _nan_to_none({
        "total_hosts": total_hosts,
        "alert_count": alert_count,
        "avg_cpu_usage": avg_cpu,
        "avg_mem_usage_pct": avg_mem_pct,
        "avg_disk_util": avg_disk_util,
        "total_net_in_mbps": total_net,
        "health_score_avg": health,
        "data_time_range": {"start": t_min[:16] if len(t_min) > 16 else t_min[:10], "end": t_max[:16] if len(t_max) > 16 else t_max[:10]},
        "latest_update": t_max[:16] if len(t_max) > 16 else t_max[:10],
    })


@app.get("/api/trend")
def api_trend(
    metric: str = Query(..., description="逗号分隔的指标名，如 cpu_usage,mem_used"),
    hours: int = Query(168, description="最近 N 小时"),
    hostids: str = Query("all", description="逗号分隔的 hostid 列表，all=所有主机均值"),
):
    """时序趋势数据"""
    pw = DATA["pref_wide"]
    metrics = [m.strip() for m in metric.split(",") if m.strip() in PREF_METRICS]
    if not metrics:
        return {"metric": metric, "series": []}

    t_max = pw["hour_bucket"].max()
    t_min = t_max - pd.Timedelta(hours=hours)
    mask = pw["hour_bucket"] >= t_min
    df = pw.loc[mask].copy()

    result = {"metric": metric, "series": []}

    if hostids.strip().lower() == "all":
        # 所有主机按小时汇总均值
        grp_cols = ["hour_bucket"]
        agg_dict = {m: "mean" for m in metrics}
        agg = df.groupby(grp_cols, as_index=False).agg(agg_dict)
        # 生成一个 "all" 系列
        for m in metrics:
            series_data = []
            for _, row in agg.iterrows():
                ts = row["hour_bucket"]
                val = row[m]
                if pd.notna(val):
                    series_data.append([str(ts), round(float(val), 2)])
            result["series"].append({
                "hostid": "all",
                "hostname": "全部主机均值",
                "metric": m,
                "data": series_data,
            })
    else:
        host_list = [h.strip() for h in hostids.split(",") if h.strip()]
        df = df[df["hostid"].isin(host_list)]
        for hid in host_list:
            hdf = df[df["hostid"] == hid].sort_values("hour_bucket")
            if hdf.empty:
                continue
            hostname = hdf["hostname"].iloc[0] if "hostname" in hdf.columns else hid
            for m in metrics:
                series_data = []
                for _, row in hdf.iterrows():
                    ts = row["hour_bucket"]
                    val = row[m]
                    if pd.notna(val):
                        series_data.append([str(ts), round(float(val), 2)])
                result["series"].append({
                    "hostid": hid,
                    "hostname": str(hostname),
                    "metric": m,
                    "data": series_data,
                })

    return _nan_to_none(result)


@app.get("/api/heatmap")
def api_heatmap(
    metric: str = Query("cpu_usage", description="性能指标名"),
):
    """主机 × 小时热力图数据"""
    pw = DATA["pref_wide"]
    df = pw.copy()

    # 特殊处理：内存使用率
    if metric == "mem_usage_pct":
        df["mem_usage_pct"] = df["mem_used"] / (df["mem_used"] + df["mem_free"]) * 100
        metric = "mem_usage_pct"
    elif metric not in PREF_METRICS:
        return {"metric": metric, "hosts": [], "hostnames": [], "hours": [], "data": []}

    # 提取 hour 并 pivot
    df["hour"] = df["hour_bucket"].dt.hour

    pivot = df.pivot_table(
        index="hostid", columns="hour", values=metric, aggfunc="mean"
    )

    hosts = sorted(pivot.index.tolist())
    hours = list(range(24))
    data_matrix = []
    for h in hosts:
        row = []
        for hr in hours:
            val = pivot.loc[h, hr] if hr in pivot.columns else None
            if pd.notna(val):
                row.append(round(float(val), 2))
            else:
                row.append(None)
        data_matrix.append(row)

    # hostname 映射
    hostnames = df.groupby("hostid")["hostname"].first().to_dict()

    return _nan_to_none({
        "metric": metric,
        "hosts": hosts,
        "hostnames": [str(hostnames.get(h, h)) for h in hosts],
        "hours": [f"{h:02d}:00" for h in hours],
        "data": data_matrix,
    })


@app.get("/api/disk-ranking")
def api_disk_ranking(
    metric: str = Query("util", description="磁盘子指标: util/await/read/write/avgrq/svctm/rqm"),
    limit: int = Query(10, description="返回 Top N"),
):
    """磁盘指标排行 — Top N 主机×磁盘组合"""
    ds = DATA["disk_host_summary"]
    # 筛选指定子指标的所有磁盘
    pattern = f"_{metric}$"
    mask = ds["mod"].str.match(rf"^sd[a-z]_{metric}$")
    sub = ds.loc[mask].copy()

    if sub.empty:
        return {"metric": metric, "ranking": []}

    # 解析磁盘名
    sub["disk"] = sub["mod"].str.extract(r"^(sd[a-z])_")[0]

    # 按 avg_all 降序
    sub = sub.sort_values("avg_all", ascending=False).head(limit)

    ranking = []
    for _, row in sub.iterrows():
        ranking.append({
            "hostid": str(row["hostid"]),
            "hostname": str(row.get("hostname", row["hostid"])),
            "disk": str(row["disk"]),
            "avg": round(float(row["avg_all"]), 2),
            "max": round(float(row["max_all"]), 2),
            "p95": round(float(row.get("p95_all", 0)), 2),
            "unit": str(row.get("unit", "")),
            "desc": str(row.get("desc", "")),
        })

    return _nan_to_none({"metric": metric, "ranking": ranking})


@app.get("/api/host-detail")
def api_host_detail(hostid: str = Query(..., description="主机 ID")):
    """单主机详情"""
    hp = DATA["host_profile"]
    pw = DATA["pref_wide"]
    da = DATA["disk_anomalies"]
    pa = DATA["pref_anomalies"]

    # 主机画像
    profile_row = hp[hp["hostid"] == hostid]
    if profile_row.empty:
        return {"error": "host not found"}
    profile = profile_row.iloc[0].to_dict()
    # 转可序列化
    for k, v in profile.items():
        if isinstance(v, (np.integer,)):
            profile[k] = int(v)
        elif isinstance(v, (np.floating,)):
            profile[k] = round(float(v), 4) if not math.isnan(v) else None
        elif isinstance(v, (pd.Timestamp,)):
            profile[k] = str(v)

    # 最近 24 条时序
    hdf = pw[pw["hostid"] == hostid].sort_values("hour_bucket").tail(24)
    recent_series = {}
    for col in PREF_METRICS:
        vals = []
        for _, r in hdf.iterrows():
            v = r[col]
            vals.append({
                "time": str(r["hour_bucket"]),
                "value": round(float(v), 2) if pd.notna(v) else None,
            })
        recent_series[col] = vals

    # 异常历史
    anomalies = []
    if not pa.empty:
        pa_host = pa[pa["hostid"] == hostid]
        for _, r in pa_host.iterrows():
            anomalies.append({
                "type": "performance",
                "mod": str(r.get("mod", "")),
                "desc": str(r.get("desc", "")),
                "time": str(r["hour_bucket"]),
                "value": round(float(r["avg_value"]), 2) if pd.notna(r.get("avg_value")) else None,
                "direction": str(r.get("anomaly_direction", "")),
            })
    if not da.empty:
        da_host = da[da["hostid"] == hostid]
        for _, r in da_host.iterrows():
            anomalies.append({
                "type": "disk",
                "mod": str(r.get("mod", "")),
                "desc": str(r.get("desc", "")),
                "time": str(r["hour_bucket"]),
                "value": round(float(r["avg_value"]), 2) if pd.notna(r.get("avg_value")) else None,
                "direction": str(r.get("anomaly_direction", "")),
            })

    return _nan_to_none({
        "hostid": hostid,
        "profile": profile,
        "recent_series": recent_series,
        "anomalies": anomalies,
    })


@app.get("/api/anomalies")
def api_anomalies(
    hours: int = Query(168, description="最近 N 小时"),
):
    """最近 N 小时异常列表"""
    da = DATA["disk_anomalies"]
    pa = DATA["pref_anomalies"]

    result = []

    if not pa.empty:
        t_max_pa = pa["hour_bucket"].max()
        t_min_pa = t_max_pa - pd.Timedelta(hours=hours)
        sub_pa = pa[pa["hour_bucket"] >= t_min_pa]
        for _, r in sub_pa.iterrows():
            result.append({
                "type": "performance",
                "hostid": str(r.get("hostid", "")),
                "hostname": str(r.get("hostname", "")),
                "mod": str(r.get("mod", "")),
                "desc": str(r.get("desc", "")),
                "time": str(r["hour_bucket"]),
                "value": round(float(r["avg_value"]), 2) if pd.notna(r.get("avg_value")) else None,
                "direction": str(r.get("anomaly_direction", "")),
            })

    if not da.empty:
        t_max_da = da["hour_bucket"].max()
        t_min_da = t_max_da - pd.Timedelta(hours=hours)
        sub_da = da[da["hour_bucket"] >= t_min_da]
        for _, r in sub_da.iterrows():
            result.append({
                "type": "disk",
                "hostid": str(r.get("hostid", "")),
                "hostname": str(r.get("hostname", "")),
                "mod": str(r.get("mod", "")),
                "desc": str(r.get("desc", "")),
                "time": str(r["hour_bucket"]),
                "value": round(float(r["avg_value"]), 2) if pd.notna(r.get("avg_value")) else None,
                "direction": str(r.get("anomaly_direction", "")),
            })

    return _nan_to_none({"anomalies": result, "count": len(result)})


@app.get("/api/network")
def api_network(
    hours: int = Query(168, description="最近 N 小时"),
):
    """网络流量趋势 — 所有主机汇总的 net_in / net_out"""
    pw = DATA["pref_wide"]
    t_max = pw["hour_bucket"].max()
    t_min = t_max - pd.Timedelta(hours=hours)
    mask = pw["hour_bucket"] >= t_min
    df = pw.loc[mask].copy()

    # 按小时汇总
    agg = df.groupby("hour_bucket", as_index=False).agg(
        {"net_in": "sum", "net_out": "sum"}
    ).sort_values("hour_bucket")

    net_in = []
    net_out = []
    for _, r in agg.iterrows():
        ts = str(r["hour_bucket"])
        ni = r["net_in"]
        no = r["net_out"]
        net_in.append([ts, round(float(ni), 2) if pd.notna(ni) else 0])
        net_out.append([ts, round(float(no), 2) if pd.notna(no) else 0])

    return _nan_to_none({
        "hours": hours,
        "net_in": net_in,
        "net_out": net_out,
    })


@app.get("/api/hosts")
def api_hosts():
    """返回所有主机基本信息列表"""
    hp = DATA["host_profile"]
    hosts = []
    # 磁盘 util 列
    disk_util_cols = [c for c in hp.columns if c.startswith("avg_") and c.endswith("_util")]

    for _, r in hp.iterrows():
        avg_disk_util = round(float(r[disk_util_cols].mean()), 1) if disk_util_cols and pd.notna(r[disk_util_cols].iloc[0]) else 0.0
        hosts.append({
            "hostid": str(r["hostid"]),
            "hostname": str(r.get("hostname", "")),
            "owner": str(r.get("owner", "")),
            "model": str(r.get("model", "")),
            "location1": str(r.get("location1", "")),
            "location2": str(r.get("location2", "")),
            "health_score": round(float(r["health_score"]), 1) if "health_score" in hp.columns and pd.notna(r.get("health_score")) else None,
            "anomaly_count": int(r["anomaly_count"]) if "anomaly_count" in hp.columns and pd.notna(r.get("anomaly_count")) else 0,
            "avg_cpu_usage": round(float(r["avg_cpu_usage"]), 1) if "avg_cpu_usage" in hp.columns and pd.notna(r.get("avg_cpu_usage")) else None,
            "max_cpu_usage": round(float(r["max_cpu_usage"]), 1) if "max_cpu_usage" in hp.columns and pd.notna(r.get("max_cpu_usage")) else None,
            "avg_load1": round(float(r["avg_load1"]), 2) if "avg_load1" in hp.columns and pd.notna(r.get("avg_load1")) else None,
            "avg_mem_used": round(float(r["avg_mem_used"]), 1) if "avg_mem_used" in hp.columns and pd.notna(r.get("avg_mem_used")) else None,
            "avg_mem_free": round(float(r["avg_mem_free"]), 1) if "avg_mem_free" in hp.columns and pd.notna(r.get("avg_mem_free")) else None,
            "avg_disk_util": avg_disk_util,
        })
    return _nan_to_none({"hosts": hosts, "total": len(hosts)})


# =====================================================================
#  静态文件挂载 + 根路由 (必须放在最后)
# =====================================================================
STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/dashboard.html")


app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")


if __name__ == "__main__":
    import sys
    import uvicorn
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    uvicorn.run(app, host="127.0.0.1", port=port)
