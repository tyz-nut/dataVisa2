"""
数据库配置 — 运维监控大屏
======================
MySQL 连接管理，供 analysis.py 和 server.py 共用。
"""
from sqlalchemy import create_engine

DB_CONFIG = {
    "host": "localhost",
    "port": 3306,
    "user": "root",
    "password": "root",
    "database": "ops_monitor",
    "charset": "utf8mb4",
}


def get_engine():
    """创建 SQLAlchemy 引擎（含连接池）"""
    url = (
        f"mysql+pymysql://{DB_CONFIG['user']}:{DB_CONFIG['password']}"
        f"@{DB_CONFIG['host']}:{DB_CONFIG['port']}/{DB_CONFIG['database']}"
        f"?charset={DB_CONFIG['charset']}"
    )
    return create_engine(url, pool_size=5, pool_recycle=3600)
