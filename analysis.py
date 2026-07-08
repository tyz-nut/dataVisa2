#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Four-table joint data analysis script
=====================================
1. ER diagram
2. Timestamp parsing (milliseconds -> human-readable datetime)
3. Hourly aggregation (mean, max, min, sample count)
4. Output summary Markdown report
"""

import pandas as pd
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import datetime
import os
import sys

# 确保可以导入同目录的 db_config
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_config import get_engine

# ============================================================
# 全局开关：是否同步写入 MySQL
# ============================================================
WRITE_TO_MYSQL = True

# ============================================================
# 0. Paths & Read
# ============================================================
BASE = r'd:\code\python\try\数据分析'

# MySQL 引擎（惰性初始化，仅当 WRITE_TO_MYSQL=True 时创建）
_engine = None


def _mysql_engine():
    global _engine
    if _engine is None:
        _engine = get_engine()
    return _engine


def _to_mysql(df, table_name):
    """将 DataFrame 写入 MySQL，表不存在则自动创建。"""
    if not WRITE_TO_MYSQL:
        return
    try:
        df.to_sql(
            table_name,
            _mysql_engine(),
            if_exists='replace',
            index=False,
            method='multi',
            chunksize=1000,
        )
        print(f"  [MySQL] 已写入表 `{table_name}` — {len(df)} 行 × {len(df.columns)} 列")
    except Exception as e:
        print(f"  [MySQL ERROR] 写入表 `{table_name}` 失败: {e}")

mod    = pd.read_csv(os.path.join(BASE, '原始数据', 'mod_detail.dat'),  sep='\t')
host   = pd.read_csv(os.path.join(BASE, '原始数据', 'host_detail.dat'), sep='\t')
disk   = pd.read_csv(os.path.join(BASE, '原始数据', 'disk_tsar.dat'),   sep='\t')
pref   = pd.read_csv(os.path.join(BASE, '原始数据', 'pref_tsar.dat'),   sep='\t')

# ============================================================
# 1. ER Diagram (matplotlib)
# ============================================================
def draw_er():
    """Clean ER diagram: 4 entity boxes with PK/FK markers and relationship lines."""
    fig, ax = plt.subplots(1, 1, figsize=(20, 11))
    ax.set_xlim(0, 20)
    ax.set_ylim(0, 11)
    ax.axis('off')
    ax.set_facecolor('#fcfcfb')

    # ---------- palette (from reference palette, adapted for entities) ----------
    C_HOST  = '#2a78d6'   # blue
    C_MOD   = '#1baf7a'   # aqua
    C_DISK  = '#4a3aa7'   # violet
    C_PREF  = '#eb6834'   # orange
    INK     = '#0b0b0b'
    MUTED   = '#52514e'
    GRID    = '#e1e0d9'
    LINE_C  = '#898781'

    # ---------- entity drawing helper ----------
    def draw_entity(x, y, w, title, columns, color):
        """Draw a clean entity box at (x,y) with given width.
        columns: list of (col_name, role)  role in {'PK','FK',''}
        Returns (x, y, w, total_h, col_positions) where col_positions maps col_name→(cx, cy).
        """
        row_h = 0.38
        header_h = 0.55
        pad_bottom = 0.12
        total_h = header_h + len(columns) * row_h + pad_bottom

        # body
        body = plt.Rectangle((x, y), w, total_h, facecolor='white',
                             edgecolor=color, linewidth=1.6, zorder=2)
        ax.add_patch(body)

        # header
        header = plt.Rectangle((x, y + total_h - header_h), w, header_h,
                               facecolor=color, edgecolor='none', zorder=3)
        ax.add_patch(header)
        ax.text(x + w / 2, y + total_h - header_h / 2, title,
                ha='center', va='center', fontsize=11, fontweight='bold',
                color='white', zorder=4)

        # header separator
        sep_y = y + total_h - header_h
        ax.plot([x, x + w], [sep_y, sep_y], color=color, linewidth=1.5, zorder=3)

        col_positions = {}
        for i, (col_name, role) in enumerate(columns):
            cy = y + total_h - header_h - 0.22 - i * row_h

            if role == 'PK':
                label = f'PK  {col_name}'
                fw = 'bold'
                c = INK
            elif role == 'FK':
                label = f'FK  {col_name}'
                fw = 'normal'
                c = MUTED
            else:
                label = f'      {col_name}'
                fw = 'normal'
                c = MUTED

            ax.text(x + 0.3, cy, label, ha='left', va='center',
                    fontsize=9, fontfamily='monospace', fontweight=fw,
                    color=c, zorder=4)
            col_positions[col_name] = (x + 0.3, cy)

            # subtle row rule
            if i < len(columns) - 1:
                rule_y = cy - row_h / 2
                ax.plot([x + 0.2, x + w - 0.2], [rule_y, rule_y],
                        color=GRID, linewidth=0.5, zorder=2)

        return total_h, col_positions

    # ---------- relationship line helper ----------
    def draw_rel_line(x1, y1, x2, y2, label, color=LINE_C):
        """Draw a line from (x1,y1) to (x2,y2) with a label at midpoint."""
        ax.plot([x1, x2], [y1, y2], color=color, linewidth=1.6, zorder=1)
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        # slight offset so label doesn't sit on the line
        ax.text(mx, my + 0.15, label, ha='center', va='bottom',
                fontsize=8.5, fontweight='bold', color=MUTED,
                bbox=dict(boxstyle='round,pad=0.2', facecolor='#fcfcfb',
                          edgecolor='none', alpha=0.9), zorder=5)

    def draw_rel_elbow(x1, y1, x2, y2, label, color=LINE_C):
        """Draw an elbow line: vertical from (x1,y1) → mid → horizontal to (x2,y2)."""
        my = (y1 + y2) / 2
        ax.plot([x1, x1], [y1, my], color=color, linewidth=1.6, zorder=1)
        ax.plot([x1, x2], [my, my], color=color, linewidth=1.6, zorder=1)
        ax.plot([x2, x2], [my, y2], color=color, linewidth=1.6, zorder=1)
        # label on the horizontal segment
        mx = (x1 + x2) / 2
        ax.text(mx, my + 0.18, label, ha='center', va='bottom',
                fontsize=8.5, fontweight='bold', color=MUTED,
                bbox=dict(boxstyle='round,pad=0.2', facecolor='#fcfcfb',
                          edgecolor='none', alpha=0.9), zorder=5)

    # ---------- place the four entities ----------
    BOX_W  = 6.2
    TOP_Y  = 7.0
    BOT_Y  = 2.5

    # host_detail  (top-left)
    host_cols = [
        ('hostid',     'PK'),
        ('hostname',   ''),
        ('owner',      ''),
        ('model',      ''),
        ('location1',  ''),
        ('location2',  ''),
    ]
    h_host, _ = draw_entity(1.2, TOP_Y, BOX_W, 'host_detail', host_cols, C_HOST)

    # mod_detail  (top-right)
    mod_cols = [
        ('mod',   'PK'),
        ('type',  ''),
        ('desc',  ''),
        ('unit',  ''),
        ('tag',   ''),
    ]
    h_mod, _ = draw_entity(12.6, TOP_Y + 0.4, BOX_W, 'mod_detail', mod_cols, C_MOD)

    # disk_tsar  (bottom-left)
    disk_cols = [
        ('ts',      ''),
        ('hostid',  'FK'),
        ('type',    ''),
        ('mod',     'FK'),
        ('value',   ''),
        ('tag',     ''),
    ]
    h_disk, pos_disk = draw_entity(1.2, BOT_Y, BOX_W, 'disk_tsar', disk_cols, C_DISK)

    # pref_tsar  (bottom-right)
    pref_cols = [
        ('ts',      ''),
        ('hostid',  'FK'),
        ('type',    ''),
        ('mod',     'FK'),
        ('value',   ''),
        ('tag',     ''),
    ]
    h_pref, pos_pref = draw_entity(12.6, BOT_Y, BOX_W, 'pref_tsar', pref_cols, C_PREF)

    # ---------- relationship lines ----------
    # host_detail → disk_tsar  (hostid, straight down)
    host_bottom_x = 1.2 + BOX_W * 0.28
    disk_top_y    = BOT_Y + h_disk
    pref_top_y    = BOT_Y + h_pref
    host_bottom_y = TOP_Y

    draw_rel_line(host_bottom_x, host_bottom_y,
                  host_bottom_x, disk_top_y, 'hostid  1:N')

    # host_detail → pref_tsar  (hostid, elbow)
    host_bottom_x2 = 1.2 + BOX_W * 0.62
    pref_top_x     = 12.6 + BOX_W * 0.28
    draw_rel_elbow(host_bottom_x2, host_bottom_y,
                   pref_top_x, pref_top_y, 'hostid  1:N')

    # mod_detail → pref_tsar  (mod, straight down)
    mod_bottom_x = 12.6 + BOX_W * 0.72
    pref_top_x2  = 12.6 + BOX_W * 0.72
    mod_bottom_y = TOP_Y + 0.4

    draw_rel_line(mod_bottom_x, mod_bottom_y,
                  pref_top_x2, pref_top_y, 'mod  1:N')

    # mod_detail → disk_tsar  (mod, elbow)
    mod_bottom_x2 = 12.6 + BOX_W * 0.28
    disk_top_x2   = 1.2 + BOX_W * 0.72
    draw_rel_elbow(mod_bottom_x2, mod_bottom_y,
                   disk_top_x2, disk_top_y, 'mod  1:N')

    # ---------- title ----------
    ax.text(10, 10.4, 'Four-Table ER Diagram', ha='center', va='center',
            fontsize=18, fontweight='bold', color=INK)
    ax.text(10, 9.85, 'Dimension tables (top)  ──1:N──▶  Fact tables (bottom)',
            ha='center', va='center', fontsize=10, color=MUTED)

    # ---------- compact color legend ----------
    legend_items = [
        (C_HOST, 'host_detail'), (C_MOD, 'mod_detail'),
        (C_DISK, 'disk_tsar'),   (C_PREF, 'pref_tsar'),
    ]
    legend_y = 1.2
    total_legend_w = len(legend_items) * 4.8
    start_x = (20 - total_legend_w) / 2
    for k, (c, lbl) in enumerate(legend_items):
        lx = start_x + k * 4.8
        ax.add_patch(plt.Rectangle((lx, legend_y), 0.35, 0.35,
                                   facecolor=c, edgecolor='none'))
        ax.text(lx + 0.5, legend_y + 0.175, lbl, ha='left', va='center',
                fontsize=9, color=MUTED)

    plt.tight_layout(pad=1)
    out_path = os.path.join(BASE, '报告与图表', 'er_diagram.png')
    fig.savefig(out_path, dpi=150, bbox_inches='tight', facecolor='#fcfcfb')
    plt.close(fig)
    print(f"[OK] ER diagram saved: {out_path}")

draw_er()

# ============================================================
# 2. Timestamp Parsing (ms -> YYYY-MM-DD HH:MM)
# ============================================================
print("\n" + "=" * 70)
print("TIMESTAMP PARSING (milliseconds -> human-readable)")
print("=" * 70)

disk['dt'] = pd.to_datetime(disk['ts'], unit='ms')
disk_dt_min = disk['dt'].min()
disk_dt_max = disk['dt'].max()
print(f"disk_tsar time range: {disk_dt_min}  ~  {disk_dt_max}")
print(f"  Duration: {disk_dt_max - disk_dt_min}")

pref['dt'] = pd.to_datetime(pref['ts'], unit='ms')
pref_dt_min = pref['dt'].min()
pref_dt_max = pref['dt'].max()
print(f"pref_tsar time range: {pref_dt_min}  ~  {pref_dt_max}")
print(f"  Duration: {pref_dt_max - pref_dt_min}")

print(f"\nOverlapping range: {max(disk_dt_min, pref_dt_min)} ~ {min(disk_dt_max, pref_dt_max)}")
print(f"disk_tsar extra coverage: {pref_dt_max} ~ {disk_dt_max} (only in disk_tsar)")

# Sampling interval analysis
print("\n--- Sampling Interval Analysis ---")
for name, df in [('disk_tsar', disk), ('pref_tsar', pref)]:
    sample_ts = df.groupby(['hostid', 'mod'])['ts'].apply(list).iloc[0]
    if len(sample_ts) >= 2:
        diffs = np.diff(sorted(sample_ts))
        print(f"{name}: first series ({df.iloc[0]['hostid']}, {df.iloc[0]['mod']})"
              f"  interval = {diffs[0]}ms = {diffs[0]/1000}s = {diffs[0]/60000}min")

# Show first few timestamp parsing examples
print("\n--- disk_tsar timestamp examples (first 5 rows) ---")
for i, row in disk.head(5).iterrows():
    dt = row['dt']
    print(f"  ts={row['ts']:>15}  =>  {dt.strftime('%Y-%m-%d %H:%M:%S')}"
          f"  (host={row['hostid']}, mod={row['mod']}, value={row['value']})")

print("\n--- pref_tsar timestamp examples (first 5 rows) ---")
for i, row in pref.head(5).iterrows():
    dt = row['dt']
    print(f"  ts={row['ts']:>15}  =>  {dt.strftime('%Y-%m-%d %H:%M:%S')}"
          f"  (host={row['hostid']}, mod={row['mod']}, value={row['value']})")

# ============================================================
# 3. Hourly Aggregation
# ============================================================
print("\n" + "=" * 70)
print("HOURLY AGGREGATION (avg, max, min, sample_count per hour bucket)")
print("=" * 70)

def hourly_agg(df, name):
    """Aggregate time-series data by hostid + mod + hour"""
    df = df.copy()
    df['hour_bucket'] = df['dt'].dt.floor('h')
    grouped = df.groupby(['hostid', 'type', 'mod', 'tag', 'hour_bucket']).agg(
        avg_value=('value', 'mean'),
        max_value=('value', 'max'),
        min_value=('value', 'min'),
        sample_count=('value', 'count'),
    ).reset_index()
    grouped['avg_value'] = grouped['avg_value'].round(4)
    grouped['max_value'] = grouped['max_value'].round(4)
    grouped['min_value'] = grouped['min_value'].round(4)
    print(f"\n--- {name}: {len(grouped)} rows after hourly aggregation ---")
    print(f"  Granularity: hostid + type + mod + tag + hour_bucket")
    print(f"  Metrics: avg_value, max_value, min_value, sample_count")
    return grouped

disk_hourly = hourly_agg(disk, 'disk_tsar')
pref_hourly = hourly_agg(pref, 'pref_tsar')

# Show sample results
print("\n--- disk_tsar hourly aggregation sample (first 10 rows) ---")
print(disk_hourly.head(10).to_string(index=False))

print("\n--- pref_tsar hourly aggregation sample (first 10 rows) ---")
print(pref_hourly.head(10).to_string(index=False))

# Save results
disk_hourly.to_csv(os.path.join(BASE, '处理数据', 'disk_tsar_hourly.csv'), index=False)
pref_hourly.to_csv(os.path.join(BASE, '处理数据', 'pref_tsar_hourly.csv'), index=False)
print("\n[OK] Hourly aggregation tables saved: disk_tsar_hourly.csv, pref_tsar_hourly.csv")

# 同步写入 MySQL
if WRITE_TO_MYSQL:
    _to_mysql(host, 'host_detail')
    _to_mysql(mod, 'mod_detail')
_to_mysql(disk_hourly, 'disk_tsar_hourly')
_to_mysql(pref_hourly, 'pref_tsar_hourly')

# ============================================================
# 4. Summary Statistics
# ============================================================
print("\n" + "=" * 70)
print("SUMMARY STATISTICS")
print("=" * 70)

print(f"""
Table              Rows        Description
{'-'*55}
mod_detail        {len(mod):>5}       Metric definition table (dimension)
host_detail       {len(host):>5}       Host info table (dimension)
disk_tsar         {len(disk):>6}      Disk monitoring time-series (fact)
pref_tsar         {len(pref):>6}      Performance monitoring time-series (fact)
""")

# Records per host
print("--- Records per host ---")
disk_by_host = disk.groupby('hostid').size().sort_values(ascending=False)
pref_by_host = pref.groupby('hostid').size().sort_values(ascending=False)
print("\ndisk_tsar records per host:")
for h, c in disk_by_host.items():
    print(f"  {h}: {c}")
print(f"\npref_tsar records per host:")
for h, c in pref_by_host.items():
    print(f"  {h}: {c}")

# Metric breakdown
print(f"\n--- Metric breakdown ---")
disk_metrics = mod[mod['type'] == 'disk']['mod'].tolist()
pref_metrics = mod[mod['type'] == 'pref']['mod'].tolist()
print(f"mod_detail: type='disk' metrics ({len(disk_metrics)}): {disk_metrics}")
print(f"mod_detail: type='pref' metrics ({len(pref_metrics)}): {pref_metrics}")

# disk_tsar unique metrics actually present
print(f"\ndisk_tsar unique mod values ({len(disk['mod'].unique())}): {sorted(disk['mod'].unique())}")
print(f"pref_tsar unique mod values ({len(pref['mod'].unique())}): {sorted(pref['mod'].unique())}")

# Host details
print(f"\n--- Host details ---")
print(host.to_string(index=False))

print("\n===== Analysis complete =====")


# ============================================================
# 阶段一：数据处理 —— 大屏就绪数据准备
# ============================================================
# 本阶段将运维监控原始数据加工为数据大屏可直接消费的"就绪数据"。
# 产出 10 个 CSV 文件，全部位于 处理数据/ 目录下。

print("\n" + "=" * 70)
print("阶段一：数据处理 —— 大屏就绪数据准备")
print("=" * 70)

OUT_DIR = os.path.join(BASE, '处理数据')

# ============================================================
# 步骤 1.1：读取并理解现有数据
# ============================================================
print("\n--- 步骤 1.1：加载四张表 ---")

# 1.1.1 加载四张表
host_detail = pd.read_csv(os.path.join(BASE, '原始数据', 'host_detail.dat'), sep='\t')
mod_detail  = pd.read_csv(os.path.join(BASE, '原始数据', 'mod_detail.dat'),  sep='\t')
disk_hourly = pd.read_csv(os.path.join(OUT_DIR, 'disk_tsar_hourly.csv'))
pref_hourly = pd.read_csv(os.path.join(OUT_DIR, 'pref_tsar_hourly.csv'))

# 1.1.2 打印各表基本信息
for name, df in [('host_detail', host_detail), ('mod_detail', mod_detail),
                 ('disk_hourly', disk_hourly), ('pref_hourly', pref_hourly)]:
    print(f"\n{'='*50}")
    print(f"表: {name}")
    print(f"  行数: {len(df)}")
    print(f"  列名: {list(df.columns)}")
    print(f"  前3行预览:")
    print(df.head(3).to_string(index=False))
    print(f"  dtypes:")
    print(df.dtypes.to_string())

print("\n[OK] 步骤 1.1 — 四张表已加载")

# ============================================================
# 步骤 1.2：维度表宽表 JOIN
# ============================================================
print("\n--- 步骤 1.2：维度表宽表 JOIN ---")

# 构造用于 JOIN 的维度子集
host_cols_for_join = host_detail[['hostid', 'hostname', 'owner', 'model', 'location1', 'location2']]
# 注：不包含 tag 列，因为时序数据中已有 tag（值相同），避免 merge 时列名冲突
mod_cols_for_join  = mod_detail[['mod', 'desc', 'unit']]

# 记录 JOIN 前行数
n_disk_before = len(disk_hourly)
n_pref_before = len(pref_hourly)

# 1.2.1 JOIN host_detail 元数据
disk_hourly = disk_hourly.merge(host_cols_for_join, on='hostid', how='left')
pref_hourly = pref_hourly.merge(host_cols_for_join, on='hostid', how='left')

# 1.2.2 JOIN mod_detail 元数据
disk_hourly = disk_hourly.merge(mod_cols_for_join, on='mod', how='left')
pref_hourly = pref_hourly.merge(mod_cols_for_join, on='mod', how='left')

# 1.2.3 验证 JOIN 结果
assert len(disk_hourly) == n_disk_before, \
    f"disk_hourly 行数变化: {n_disk_before} -> {len(disk_hourly)}"
assert len(pref_hourly) == n_pref_before, \
    f"pref_hourly 行数变化: {n_pref_before} -> {len(pref_hourly)}"

new_cols = ['hostname', 'owner', 'model', 'location1', 'location2', 'desc', 'unit']
for name, df in [('disk_hourly', disk_hourly), ('pref_hourly', pref_hourly)]:
    missing = [c for c in new_cols if c not in df.columns]
    assert not missing, f"{name} 缺少列: {missing}"
    print(f"  {name}: JOIN 后列数={len(df.columns)}, 行数={len(df)} (未变)")

print("[OK] 步骤 1.2 — 维度表 JOIN 完成，行数不变")

# ============================================================
# 步骤 1.3：时序宽表透视（Pivot to Wide Format）
# ============================================================
print("\n--- 步骤 1.3：时序宽表透视 ---")

# 统一 hour_bucket 为 datetime 类型
disk_hourly['hour_bucket'] = pd.to_datetime(disk_hourly['hour_bucket'])
pref_hourly['hour_bucket'] = pd.to_datetime(pref_hourly['hour_bucket'])

# 公共 index 列
index_cols = ['hostid', 'hostname', 'owner', 'model', 'location1', 'location2', 'hour_bucket']

# 1.3.1 pref_tsar 宽表
print("  透视 pref_hourly -> pref_wide ...")
pref_wide = pref_hourly.pivot_table(
    index=index_cols,
    columns='mod',
    values='avg_value',
    aggfunc='mean'  # 同 key 多条时取均值
).reset_index()
# 展平多级列名
pref_wide.columns.name = None

# 1.3.2 disk_tsar 宽表
print("  透视 disk_hourly -> disk_wide ...")
disk_wide = disk_hourly.pivot_table(
    index=index_cols,
    columns='mod',
    values='avg_value',
    aggfunc='mean'
).reset_index()
disk_wide.columns.name = None

# 1.3.3 处理缺失值：forward fill 限 3 小时内
def limited_ffill(df, max_hours=3):
    """按 hostid 分组做 forward fill，限 max_hours 小时内。"""
    df = df.copy()
    metric_cols = [c for c in df.columns if c not in index_cols]
    # 按 hostid 分组，按时间排序
    for hostid_val, grp in df.groupby('hostid'):
        grp = grp.sort_values('hour_bucket')
        idx = grp.index
        for col in metric_cols:
            # forward fill
            filled = grp[col].ffill(limit=None)
            # 计算 ffill 后的时间差，超过 max_hours 的还原为 NaN
            last_valid_idx = grp[col].last_valid_index() if grp[col].notna().any() else None
            for i in range(1, len(grp)):
                curr_idx = grp.index[i]
                prev_idx = grp.index[i-1]
                if pd.isna(grp.loc[curr_idx, col]) and not pd.isna(filled.loc[curr_idx]):
                    # 找到上一个有效值的行
                    time_diff = (grp.loc[curr_idx, 'hour_bucket'] -
                                 grp.loc[prev_idx, 'hour_bucket'])
                    if time_diff > pd.Timedelta(hours=max_hours):
                        filled.loc[curr_idx] = np.nan
                    else:
                        # 还需要检查最近一个实际有值的行
                        pass
                # 简化处理：检查 ffill 行与上一个实际有值行的时间差
            # 更稳健的做法：对每个 ffill 位置，找上一个 actual value 的时间
            actual_values = grp[col].notna()
            for i in range(len(grp)):
                if pd.isna(grp.iloc[i][col]) and not pd.isna(filled.iloc[i]):
                    # 找到 i 之前最近的 actual value
                    prev_actual = [j for j in range(i-1, -1, -1) if actual_values.iloc[j]]
                    if prev_actual:
                        gap = grp.iloc[i]['hour_bucket'] - grp.iloc[prev_actual[0]]['hour_bucket']
                        if gap > pd.Timedelta(hours=max_hours):
                            filled.iloc[i] = np.nan
            df.loc[idx, col] = filled.loc[:]
        return df

    # 整体处理
    sorted_indices = []
    for hostid_val, grp in df.groupby('hostid'):
        grp_sorted = grp.sort_values('hour_bucket')
        sorted_indices.extend(grp_sorted.index.tolist())
    df = df.loc[sorted_indices].sort_index()

    for hostid_val in df['hostid'].unique():
        mask = df['hostid'] == hostid_val
        grp = df.loc[mask].sort_values('hour_bucket')
        for col in metric_cols:
            series = grp[col].copy()
            actual_mask = series.notna()
            if not actual_mask.any():
                continue
            # 构建 ffill 系列
            filled_series = series.ffill()
            # 对每个位置，找到前一个实际有值的行，检查时间差
            last_actual_time = None
            for idx_val in grp.index:
                t = grp.loc[idx_val, 'hour_bucket']
                if actual_mask.loc[idx_val]:
                    last_actual_time = t
                elif not pd.isna(filled_series.loc[idx_val]) and last_actual_time is not None:
                    gap = t - last_actual_time
                    if gap > pd.Timedelta(hours=max_hours):
                        filled_series.loc[idx_val] = np.nan
            df.loc[mask, col] = filled_series.values
    return df

disk_wide = limited_ffill(disk_wide, max_hours=3)
pref_wide = limited_ffill(pref_wide, max_hours=3)

print(f"  pref_wide: {pref_wide.shape[0]} 行 × {pref_wide.shape[1]} 列")
print(f"  disk_wide: {disk_wide.shape[0]} 行 × {disk_wide.shape[1]} 列")

# 列出指标列名
pref_metric_cols = [c for c in pref_wide.columns if c not in index_cols]
disk_metric_cols = [c for c in disk_wide.columns if c not in index_cols]
print(f"  pref 指标列 ({len(pref_metric_cols)}): {pref_metric_cols}")
print(f"  disk 指标列 ({len(disk_metric_cols)}): {disk_metric_cols[:10]}... (共 {len(disk_metric_cols)} 列)")

# 1.3.4 保存宽表
pref_wide.to_csv(os.path.join(OUT_DIR, 'pref_wide.csv'), index=False)
disk_wide.to_csv(os.path.join(OUT_DIR, 'disk_wide.csv'), index=False)
print("[OK] 步骤 1.3 — 宽表已保存: pref_wide.csv, disk_wide.csv")

_to_mysql(pref_wide, 'pref_wide')
_to_mysql(disk_wide, 'disk_wide')

# ============================================================
# 步骤 1.4：多粒度聚合
# ============================================================
print("\n--- 步骤 1.4：多粒度聚合 ---")

# 1.4.1 日级聚合（daily）
print("  计算日级聚合 ...")

disk_hourly['day_bucket'] = disk_hourly['hour_bucket'].dt.floor('D')
pref_hourly['day_bucket'] = pref_hourly['hour_bucket'].dt.floor('D')

daily_agg_spec = {
    'avg_value': 'mean',
    'max_value': 'max',
    'min_value': 'min',
    'sample_count': 'sum',
}

# disk daily
disk_daily_raw = disk_hourly.groupby(['hostid', 'mod', 'day_bucket']).agg(
    avg_daily=('avg_value', 'mean'),
    max_daily=('max_value', 'max'),
    min_daily=('min_value', 'min'),
    p95_daily=('avg_value', lambda x: x.quantile(0.95)),
    sample_daily=('sample_count', 'sum'),
).reset_index()
# 保留维度信息
disk_daily = disk_daily_raw.merge(host_cols_for_join, on='hostid', how='left')
disk_daily = disk_daily.merge(mod_cols_for_join, on='mod', how='left')

# pref daily
pref_daily_raw = pref_hourly.groupby(['hostid', 'mod', 'day_bucket']).agg(
    avg_daily=('avg_value', 'mean'),
    max_daily=('max_value', 'max'),
    min_daily=('min_value', 'min'),
    p95_daily=('avg_value', lambda x: x.quantile(0.95)),
    sample_daily=('sample_count', 'sum'),
).reset_index()
pref_daily = pref_daily_raw.merge(host_cols_for_join, on='hostid', how='left')
pref_daily = pref_daily.merge(mod_cols_for_join, on='mod', how='left')

disk_daily.to_csv(os.path.join(OUT_DIR, 'disk_daily.csv'), index=False)
pref_daily.to_csv(os.path.join(OUT_DIR, 'pref_daily.csv'), index=False)
print(f"  disk_daily: {len(disk_daily)} 行")
print(f"  pref_daily: {len(pref_daily)} 行")

_to_mysql(disk_daily, 'disk_daily')
_to_mysql(pref_daily, 'pref_daily')

# 1.4.2 主机级汇总（host-summary，全时段汇总）
print("  计算主机级汇总 ...")

host_agg_spec = {
    'avg_all': ('avg_value', 'mean'),
    'max_all': ('max_value', 'max'),
    'min_all': ('min_value', 'min'),
    'std_all': ('avg_value', 'std'),
    'p95_all': ('avg_value', lambda x: x.quantile(0.95)),
    'count_all': ('avg_value', 'count'),
}

disk_host_summary_raw = disk_hourly.groupby(['hostid', 'mod']).agg(**host_agg_spec).reset_index()
pref_host_summary_raw = pref_hourly.groupby(['hostid', 'mod']).agg(**host_agg_spec).reset_index()

# JOIN 维度元数据
disk_host_summary = disk_host_summary_raw.merge(host_cols_for_join, on='hostid', how='left')
disk_host_summary = disk_host_summary.merge(mod_cols_for_join, on='mod', how='left')

pref_host_summary = pref_host_summary_raw.merge(host_cols_for_join, on='hostid', how='left')
pref_host_summary = pref_host_summary.merge(mod_cols_for_join, on='mod', how='left')

disk_host_summary.to_csv(os.path.join(OUT_DIR, 'disk_host_summary.csv'), index=False)
pref_host_summary.to_csv(os.path.join(OUT_DIR, 'pref_host_summary.csv'), index=False)
print(f"  disk_host_summary: {len(disk_host_summary)} 行")
print(f"  pref_host_summary: {len(pref_host_summary)} 行")

_to_mysql(disk_host_summary, 'disk_host_summary')
_to_mysql(pref_host_summary, 'pref_host_summary')

print("[OK] 步骤 1.4 — 日级聚合和主机汇总已保存")

# ============================================================
# 步骤 1.5：异常检测与标记
# ============================================================
print("\n--- 步骤 1.5：异常检测与标记 ---")

def detect_iqr_anomalies(df, value_col='avg_value'):
    """按 (hostid, mod) 分组，基于 IQR 检测异常。返回带 is_anomaly 标记的 DataFrame。"""
    df = df.copy()
    df['is_anomaly'] = False
    df['anomaly_direction'] = ''
    # 改用 object 类型避免后续 concat 时的类型冲突
    df['anomaly_direction'] = df['anomaly_direction'].astype(object)

    for (hostid_val, mod_val), grp in df.groupby(['hostid', 'mod']):
        values = grp[value_col].dropna()
        if len(values) < 4:
            continue
        Q1 = values.quantile(0.25)
        Q3 = values.quantile(0.75)
        IQR = Q3 - Q1
        if IQR == 0:
            continue
        lower = Q1 - 1.5 * IQR
        upper = Q3 + 1.5 * IQR

        # 基于 grp 的 index 构建布尔 Series（索引对齐）
        is_low  = grp[value_col] < lower
        is_high = grp[value_col] > upper
        is_anom = is_low | is_high

        df.loc[grp.index, 'is_anomaly'] = is_anom.values
        df.loc[grp.index[is_low.values], 'anomaly_direction'] = '偏低'
        df.loc[grp.index[is_high.values], 'anomaly_direction'] = '偏高'

    return df

# 1.5.1 IQR 异常标记
print("  检测 disk_hourly 异常 ...")
disk_hourly = detect_iqr_anomalies(disk_hourly)
print("  检测 pref_hourly 异常 ...")
pref_hourly = detect_iqr_anomalies(pref_hourly)

# 1.5.2 生成异常清单
disk_anomalies = disk_hourly[disk_hourly['is_anomaly']][
    ['hostid', 'hostname', 'mod', 'desc', 'hour_bucket', 'avg_value', 'anomaly_direction']
].sort_values(['hostid', 'mod', 'hour_bucket'])

pref_anomalies = pref_hourly[pref_hourly['is_anomaly']][
    ['hostid', 'hostname', 'mod', 'desc', 'hour_bucket', 'avg_value', 'anomaly_direction']
].sort_values(['hostid', 'mod', 'hour_bucket'])

disk_anomalies.to_csv(os.path.join(OUT_DIR, 'disk_anomalies.csv'), index=False)
pref_anomalies.to_csv(os.path.join(OUT_DIR, 'pref_anomalies.csv'), index=False)
print(f"  disk_anomalies: {len(disk_anomalies)} 条异常")
print(f"  pref_anomalies: {len(pref_anomalies)} 条异常")

_to_mysql(disk_anomalies, 'disk_anomalies')
_to_mysql(pref_anomalies, 'pref_anomalies')

# 1.5.3 告警汇总统计
print("  汇总告警统计 ...")

all_anomalies = pd.concat([
    disk_anomalies.assign(source='disk'),
    pref_anomalies.assign(source='pref'),
], ignore_index=True)

alert_summary = all_anomalies.groupby('hostid').agg(
    anomaly_count=('mod', 'count'),
    affected_metrics=('mod', 'nunique'),
    latest_anomaly_time=('hour_bucket', 'max'),
).reset_index()

# 补充 hostname
alert_summary = alert_summary.merge(
    host_detail[['hostid', 'hostname']], on='hostid', how='left'
)
# 补充涉及的指标列表
metric_list = all_anomalies.groupby('hostid')['mod'].apply(
    lambda x: ', '.join(sorted(x.unique()))
).reset_index()
metric_list.columns = ['hostid', 'affected_metric_list']
alert_summary = alert_summary.merge(metric_list, on='hostid', how='left')

alert_summary.to_csv(os.path.join(OUT_DIR, 'alert_summary.csv'), index=False)
print(f"  alert_summary: {len(alert_summary)} 台主机有异常")
print(f"  总计 {alert_summary['anomaly_count'].sum()} 个异常点")

_to_mysql(alert_summary, 'alert_summary')

print("[OK] 步骤 1.5 — 异常检测完成: disk_anomalies.csv, pref_anomalies.csv, alert_summary.csv")

# ============================================================
# 步骤 1.6：衍生指标计算
# ============================================================
print("\n--- 步骤 1.6：衍生指标计算 ---")

# 1.6.1 内存使用率
print("  计算内存使用率 ...")
mem_used_df = pref_hourly[pref_hourly['mod'] == 'mem_used'][
    ['hostid', 'type', 'tag', 'hour_bucket', 'hostname', 'owner', 'model',
     'location1', 'location2', 'desc', 'unit']
].drop_duplicates()

mem_free_df = pref_hourly[pref_hourly['mod'] == 'mem_free'][
    ['hostid', 'hour_bucket', 'avg_value']
].rename(columns={'avg_value': 'mem_free_val'})

mem_used_vals = pref_hourly[pref_hourly['mod'] == 'mem_used'][
    ['hostid', 'hour_bucket', 'avg_value']
].rename(columns={'avg_value': 'mem_used_val'})

mem_merged = mem_used_vals.merge(mem_free_df, on=['hostid', 'hour_bucket'], how='inner')
mem_merged['mem_usage_pct'] = (
    mem_merged['mem_used_val'] / (mem_merged['mem_used_val'] + mem_merged['mem_free_val']) * 100
).round(4)

# 构建为 pref_hourly 格式的新记录
mem_usage_records = []
for _, row in mem_merged.iterrows():
    base = pref_hourly[(pref_hourly['hostid'] == row['hostid']) &
                       (pref_hourly['hour_bucket'] == row['hour_bucket'])].iloc[0]
    mem_usage_records.append({
        'hostid': row['hostid'],
        'type': 'pref',
        'mod': 'mem_usage_pct',
        'tag': 'mem_derived',
        'hour_bucket': row['hour_bucket'],
        'avg_value': row['mem_usage_pct'],
        'max_value': row['mem_usage_pct'],
        'min_value': row['mem_usage_pct'],
        'sample_count': 1,
        'hostname': base['hostname'],
        'owner': base['owner'],
        'model': base['model'],
        'location1': base['location1'],
        'location2': base['location2'],
        'desc': '内存使用率（衍生）',
        'unit': '%',
        'day_bucket': base.get('day_bucket', pd.NaT),
        'is_anomaly': False,
        'anomaly_direction': '',
    })

mem_usage_df = pd.DataFrame(mem_usage_records)
pref_hourly = pd.concat([pref_hourly, mem_usage_df], ignore_index=True)
print(f"  新增 mem_usage_pct 记录: {len(mem_usage_df)} 条")

# 1.6.2 磁盘繁忙度综合分
print("  计算磁盘繁忙度综合分 ...")
# 找出所有 util 和 await 指标，按磁盘设备配对
disk_devices = ['sda', 'sdb', 'sdc', 'sdd', 'sde']
busy_records = []

for dev in disk_devices:
    util_mod = f'{dev}_util'
    await_mod = f'{dev}_await'

    util_df = disk_hourly[disk_hourly['mod'] == util_mod][
        ['hostid', 'hour_bucket', 'avg_value']
    ].rename(columns={'avg_value': 'util_val'})

    await_df = disk_hourly[disk_hourly['mod'] == await_mod][
        ['hostid', 'hour_bucket', 'avg_value']
    ].rename(columns={'avg_value': 'await_val'})

    merged = util_df.merge(await_df, on=['hostid', 'hour_bucket'], how='inner')
    merged['busy_score'] = (merged['util_val'] * merged['await_val'] / 100).round(4)

    for _, row in merged.iterrows():
        base = disk_hourly[(disk_hourly['hostid'] == row['hostid']) &
                           (disk_hourly['hour_bucket'] == row['hour_bucket'])].iloc[0]
        busy_records.append({
            'hostid': row['hostid'],
            'type': 'disk',
            'mod': f'{dev}_busy',
            'tag': 'disk_derived',
            'hour_bucket': row['hour_bucket'],
            'avg_value': row['busy_score'],
            'max_value': row['busy_score'],
            'min_value': row['busy_score'],
            'sample_count': 1,
            'hostname': base['hostname'],
            'owner': base['owner'],
            'model': base['model'],
            'location1': base['location1'],
            'location2': base['location2'],
            'desc': f'磁盘{dev.upper()}繁忙度综合分（衍生）',
            'unit': '',
            'day_bucket': base.get('day_bucket', pd.NaT),
            'is_anomaly': False,
            'anomaly_direction': '',
        })

busy_df = pd.DataFrame(busy_records)
disk_hourly = pd.concat([disk_hourly, busy_df], ignore_index=True)
print(f"  新增 disk_busy 记录: {len(busy_df)} 条")

# 1.6.3 主机健康分
print("  计算主机健康分 ...")
# 从 pref_hourly（已包含 mem_usage_pct）直接计算各主机关键指标的全局均值
key_metrics = ['cpu_usage', 'mem_usage_pct', 'load1']
health_inputs = []
for m in key_metrics:
    subset = pref_hourly[pref_hourly['mod'] == m]
    if len(subset) > 0:
        avg_by_host = subset.groupby('hostid')['avg_value'].mean().reset_index()
        avg_by_host.columns = ['hostid', f'avg_{m}']
        health_inputs.append(avg_by_host)

if health_inputs:
    from functools import reduce
    health_wide = reduce(lambda a, b: a.merge(b, on='hostid', how='outer'), health_inputs)

    # 只对三者都有值的主机计算
    health_wide['health_score'] = np.nan
    cols_needed = [f'avg_{m}' for m in key_metrics]
    valid_mask = health_wide[cols_needed].notna().all(axis=1)

    if valid_mask.any():
        valid = health_wide[valid_mask].copy()
        z_cpu  = (valid['avg_cpu_usage'] - valid['avg_cpu_usage'].mean()) / valid['avg_cpu_usage'].std(ddof=0)
        z_mem  = (valid['avg_mem_usage_pct'] - valid['avg_mem_usage_pct'].mean()) / valid['avg_mem_usage_pct'].std(ddof=0)
        z_load = (valid['avg_load1'] - valid['avg_load1'].mean()) / valid['avg_load1'].std(ddof=0)

        # 权重: cpu 0.5, mem 0.3, load 0.2
        w1, w2, w3 = 0.5, 0.3, 0.2
        health_score = 100 - (w1 * z_cpu + w2 * z_mem + w3 * z_load) * 10
        health_score = health_score.clip(0, 100).round(2)

        health_wide.loc[valid_mask, 'health_score'] = health_score.values

    print(f"  健康分计算完成，覆盖 {valid_mask.sum()} 台主机")
    print(f"  健康分范围: {health_wide['health_score'].min():.2f} ~ {health_wide['health_score'].max():.2f}")

    # 合并回 pref_host_summary（作为新列）
    pref_host_summary = pref_host_summary.merge(
        health_wide[['hostid', 'health_score']], on='hostid', how='left'
    )
    # 重新保存 pref_host_summary（含健康分）
    pref_host_summary.to_csv(os.path.join(OUT_DIR, 'pref_host_summary.csv'), index=False)
    _to_mysql(pref_host_summary, 'pref_host_summary')
    print("  pref_host_summary.csv 已更新（含健康分）")
else:
    print("  [WARN] 无足够数据计算健康分")

print("[OK] 步骤 1.6 — 衍生指标计算完成")

# ============================================================
# 步骤 1.7：主机维度宽表（大屏下钻用）
# ============================================================
print("\n--- 步骤 1.7：构建主机画像宽表 ---")

# 以 host_detail 为主表
host_profile = host_detail.copy()

# 从 pref_host_summary pivot 出性能概要
pref_summary_pivot = pref_host_summary.pivot_table(
    index='hostid', columns='mod', values='avg_all'
).reset_index()
pref_summary_pivot.columns = ['hostid'] + [f'avg_{c}' for c in pref_summary_pivot.columns if c != 'hostid']

pref_max_pivot = pref_host_summary.pivot_table(
    index='hostid', columns='mod', values='max_all'
).reset_index()
pref_max_pivot.columns = ['hostid'] + [f'max_{c}' for c in pref_max_pivot.columns if c != 'hostid']

# 磁盘概要
disk_summary_pivot = disk_host_summary.pivot_table(
    index='hostid', columns='mod', values='avg_all'
).reset_index()
disk_summary_pivot.columns = ['hostid'] + [f'avg_{c}' for c in disk_summary_pivot.columns if c != 'hostid']

disk_max_pivot = disk_host_summary.pivot_table(
    index='hostid', columns='mod', values='max_all'
).reset_index()
disk_max_pivot.columns = ['hostid'] + [f'max_{c}' for c in disk_max_pivot.columns if c != 'hostid']

# LEFT JOIN 各类汇总到 host_profile
host_profile = host_profile.merge(pref_summary_pivot, on='hostid', how='left')
host_profile = host_profile.merge(pref_max_pivot, on='hostid', how='left', suffixes=('', '_pref_max_dup'))
host_profile = host_profile.merge(disk_summary_pivot, on='hostid', how='left', suffixes=('', '_disk_avg_dup'))
host_profile = host_profile.merge(disk_max_pivot, on='hostid', how='left', suffixes=('', '_disk_max_dup'))

# 健康评分
if 'health_score' in pref_host_summary.columns:
    host_health = pref_host_summary[['hostid', 'health_score']].drop_duplicates()
    host_profile = host_profile.merge(host_health, on='hostid', how='left')

# 异常统计
if len(alert_summary) > 0:
    alert_cols = alert_summary[['hostid', 'anomaly_count', 'affected_metrics']].copy()
    host_profile = host_profile.merge(alert_cols, on='hostid', how='left')
    host_profile['anomaly_count'] = host_profile['anomaly_count'].fillna(0).astype(int)
    host_profile['affected_metrics'] = host_profile['affected_metrics'].fillna(0).astype(int)
else:
    host_profile['anomaly_count'] = 0
    host_profile['affected_metrics'] = 0

# 清理重复列（merge suffixes 可能引入的）
dup_cols = [c for c in host_profile.columns if c.endswith('_pref_max_dup') or
            c.endswith('_disk_avg_dup') or c.endswith('_disk_max_dup')]
host_profile = host_profile.drop(columns=dup_cols)

host_profile.to_csv(os.path.join(OUT_DIR, 'host_profile.csv'), index=False)
print(f"  host_profile: {host_profile.shape[0]} 行 × {host_profile.shape[1]} 列")
print("[OK] 步骤 1.7 — 主机画像宽表已保存: host_profile.csv")

_to_mysql(host_profile, 'host_profile')

# ============================================================
# 步骤 1.8：数据校验与产出清单
# ============================================================
print("\n--- 步骤 1.8：数据校验与产出清单 ---")

# 收集所有产出文件
output_files = {
    'pref_wide.csv': os.path.join(OUT_DIR, 'pref_wide.csv'),
    'disk_wide.csv': os.path.join(OUT_DIR, 'disk_wide.csv'),
    'pref_daily.csv': os.path.join(OUT_DIR, 'pref_daily.csv'),
    'disk_daily.csv': os.path.join(OUT_DIR, 'disk_daily.csv'),
    'pref_host_summary.csv': os.path.join(OUT_DIR, 'pref_host_summary.csv'),
    'disk_host_summary.csv': os.path.join(OUT_DIR, 'disk_host_summary.csv'),
    'pref_anomalies.csv': os.path.join(OUT_DIR, 'pref_anomalies.csv'),
    'disk_anomalies.csv': os.path.join(OUT_DIR, 'disk_anomalies.csv'),
    'alert_summary.csv': os.path.join(OUT_DIR, 'alert_summary.csv'),
    'host_profile.csv': os.path.join(OUT_DIR, 'host_profile.csv'),
}

# 8.1 输出清单
print("\n===== 大屏就绪数据产出清单 =====")
print(f"{'文件':<30} {'行数':>8} {'列数':>8} {'说明':<20}")
print("-" * 70)

descriptions = {
    'pref_wide.csv': '性能宽表',
    'disk_wide.csv': '磁盘宽表',
    'pref_daily.csv': '性能日聚合',
    'disk_daily.csv': '磁盘日聚合',
    'pref_host_summary.csv': '主机性能汇总',
    'disk_host_summary.csv': '主机磁盘汇总',
    'pref_anomalies.csv': '性能异常清单',
    'disk_anomalies.csv': '磁盘异常清单',
    'alert_summary.csv': '告警汇总',
    'host_profile.csv': '主机画像宽表',
}

total_rows = 0
for fname, fpath in output_files.items():
    if os.path.exists(fpath):
        df_tmp = pd.read_csv(fpath)
        nrows = len(df_tmp)
        ncols = len(df_tmp.columns)
        total_rows += nrows
        desc = descriptions.get(fname, '')
        print(f"{fname:<30} {nrows:>8} {ncols:>8} {desc:<20}")
    else:
        print(f"{fname:<30} {'MISSING':>8} {'-':>8}")

print(f"===== 共 {len(output_files)} 个文件 =====")

# 8.2 数据质量检查
print("\n--- 数据质量检查 ---")

valid_hostids = set(host_detail['hostid'])
valid_mods = set(mod_detail['mod'])
# 添加衍生指标
valid_mods.update(['mem_usage_pct'])
for dev in ['sda', 'sdb', 'sdc', 'sdd', 'sde']:
    valid_mods.add(f'{dev}_busy')

all_ok = True

# 检查 hostid 有效性
for fname, fpath in output_files.items():
    if not os.path.exists(fpath):
        continue
    df_tmp = pd.read_csv(fpath)
    if 'hostid' in df_tmp.columns:
        unknown_hostids = set(df_tmp['hostid'].unique()) - valid_hostids
        if unknown_hostids:
            print(f"  [WARN] {fname}: 未知 hostid: {unknown_hostids}")
            all_ok = False

# 检查 mod 有效性
for fname, fpath in output_files.items():
    if not os.path.exists(fpath):
        continue
    if fname == 'host_profile.csv':
        continue  # host_profile 是宽表，无 mod 列
    df_tmp = pd.read_csv(fpath)
    if 'mod' in df_tmp.columns:
        unknown_mods = set(df_tmp['mod'].unique()) - valid_mods
        if unknown_mods:
            print(f"  [WARN] {fname}: 未知 mod: {unknown_mods}")
            all_ok = False

# 检查完全重复行
for fname, fpath in output_files.items():
    if not os.path.exists(fpath):
        continue
    df_tmp = pd.read_csv(fpath)
    dup_count = df_tmp.duplicated().sum()
    if dup_count > 0:
        print(f"  [INFO] {fname}: 有 {dup_count} 行重复（已保留，不影响使用）")

# 时间范围检查
print("\n--- 时间范围 ---")
if os.path.exists(os.path.join(OUT_DIR, 'pref_wide.csv')):
    pw = pd.read_csv(os.path.join(OUT_DIR, 'pref_wide.csv'))
    if 'hour_bucket' in pw.columns:
        pw['hour_bucket'] = pd.to_datetime(pw['hour_bucket'])
        print(f"  pref_wide 时间范围: {pw['hour_bucket'].min()} ~ {pw['hour_bucket'].max()}")

if os.path.exists(os.path.join(OUT_DIR, 'disk_wide.csv')):
    dw = pd.read_csv(os.path.join(OUT_DIR, 'disk_wide.csv'))
    if 'hour_bucket' in dw.columns:
        dw['hour_bucket'] = pd.to_datetime(dw['hour_bucket'])
        print(f"  disk_wide 时间范围: {dw['hour_bucket'].min()} ~ {dw['hour_bucket'].max()}")

if os.path.exists(os.path.join(OUT_DIR, 'pref_daily.csv')):
    pd_ = pd.read_csv(os.path.join(OUT_DIR, 'pref_daily.csv'))
    if 'day_bucket' in pd_.columns:
        print(f"  pref_daily 时间范围: {pd_['day_bucket'].min()} ~ {pd_['day_bucket'].max()}")

if os.path.exists(os.path.join(OUT_DIR, 'disk_daily.csv')):
    dd_ = pd.read_csv(os.path.join(OUT_DIR, 'disk_daily.csv'))
    if 'day_bucket' in dd_.columns:
        print(f"  disk_daily 时间范围: {dd_['day_bucket'].min()} ~ {dd_['day_bucket'].max()}")

if all_ok:
    print("\n[OK] 所有数据质量检查通过")
else:
    print("\n[WARN] 部分数据质量检查有警告，请查看上述信息")

# 8.3 更新报告
print("\n--- 更新分析报告 ---")
report_path = os.path.join(BASE, '报告与图表', 'analysis_report.md')
report_appendix = """

---

## 九、大屏就绪数据处理

> 处理日期：2026-07-08
> 目标：将运维监控原始数据加工为数据大屏可直接消费的"就绪数据"

### 处理步骤

| 步骤 | 名称 | 说明 |
|------|------|------|
| 1.1 | 读取现有数据 | 加载 host_detail、mod_detail、disk_hourly、pref_hourly 四张表 |
| 1.2 | 维度表 JOIN | 将 host_detail 和 mod_detail 的元数据 JOIN 到时序数据中 |
| 1.3 | 时序宽表透视 | pref_tsar 和 disk_tsar 分别 pivot 为宽表，forward fill ≤3h |
| 1.4 | 多粒度聚合 | 日级聚合 + 主机级全时段汇总 |
| 1.5 | 异常检测 | 基于 IQR 方法检测异常点，生成异常清单和告警汇总 |
| 1.6 | 衍生指标 | 内存使用率、磁盘繁忙度、主机健康分 |
| 1.7 | 主机画像 | 构建主机维度宽表，整合所有概要信息 |
| 1.8 | 数据校验 | 产出清单、hostid/mod 有效性检查、时间范围验证 |

### 产出文件清单

| 文件 | 行数 | 列数 | 说明 |
|------|------|------|------|
| pref_wide.csv | 宽表 | 性能指标按小时 pivot |
| disk_wide.csv | 宽表 | 磁盘指标按小时 pivot |
| pref_daily.csv | 日聚合 | 性能指标按日汇总（avg/max/min/p95/samples） |
| disk_daily.csv | 日聚合 | 磁盘指标按日汇总 |
| pref_host_summary.csv | 主机级 | 每主机每指标全时段统计（含健康分） |
| disk_host_summary.csv | 主机级 | 每主机每磁盘指标全时段统计 |
| pref_anomalies.csv | 异常清单 | 性能 IQR 异常点 |
| disk_anomalies.csv | 异常清单 | 磁盘 IQR 异常点 |
| alert_summary.csv | 告警汇总 | 按主机汇总异常统计 |
| host_profile.csv | 主机画像 | 主机维度的综合宽表（大屏下钻） |

### 技术要点

- **JOIN 策略**：LEFT JOIN 确保不丢失时序数据
- **Pivot**：以 `(hostid, hostname, owner, model, location1, location2, hour_bucket)` 为 index
- **缺失值**：pivot 产生的 NaN 保留，forward fill 限 3 小时内
- **异常检测**：IQR 方法（Q1 - 1.5×IQR / Q3 + 1.5×IQR），按 (hostid, mod) 分组
- **健康分**：z-score 标准化后加权求和（cpu 0.5, mem 0.3, load 0.2），clip 到 [0, 100]
"""

with open(report_path, 'a', encoding='utf-8') as f:
    f.write(report_appendix)
print(f"[OK] 报告已更新: {report_path}")

print("\n" + "=" * 70)
print("阶段一：数据处理 —— 全部完成")
print("===== 共 10 个产出文件 =====")
print("=" * 70)
