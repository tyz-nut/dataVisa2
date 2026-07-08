# 四表联合数据分析报告

> 分析日期：2026-07-08  
> 数据源：`mod_detail.dat`、`host_detail.dat`、`disk_tsar.dat`、`pref_tsar.dat`

---

## 一、数据概览

| 表名 | 行数 | 类型 | 含义 |
|------|------|------|------|
| `host_detail` | 20 | 维度表 | 主机信息（主机名、负责人、型号、机房、机柜） |
| `mod_detail` | 55 | 维度表 | 监控指标定义（指标名、类型、描述、单位、标签） |
| `pref_tsar` | 67,200 | 事实表 | 性能监控时序数据（CPU、内存、网络、负载、进程） |
| `disk_tsar` | 12,000 | 事实表 | 磁盘监控时序数据（读写、延迟、利用率） |

---

## 二、ER 关系图

![ER Diagram](er_diagram.png)

### 关联关系

```
host_detail --1:N--> disk_tsar    (关联键: hostid)
host_detail --1:N--> pref_tsar    (关联键: hostid)
mod_detail  --1:N--> disk_tsar    (关联键: mod)
mod_detail  --1:N--> pref_tsar    (关联键: mod)
```

### 详细说明

| 关联 | 基数 | 说明 |
|------|------|------|
| host_detail.hostid → disk_tsar.hostid | 1:N | 一台主机有多条磁盘监控记录 |
| host_detail.hostid → pref_tsar.hostid | 1:N | 一台主机有多条性能监控记录 |
| mod_detail.mod → disk_tsar.mod | 1:N | 一个指标定义对应多条磁盘数据点 |
| mod_detail.mod → pref_tsar.mod | 1:N | 一个指标定义对应多条性能数据点 |

**逻辑分区：** `mod_detail.type` 字段决定指标属于哪张事实表：
- `type='disk'` → `disk_tsar`（35 个磁盘指标）
- `type='pref'` → `pref_tsar`（20 个性能指标）

### 字段结构

**host_detail** (维度表 — 主机信息)

| 字段 | 类型 | 说明 |
|------|------|------|
| hostid **(PK)** | string | 主机唯一标识，如 host001~host020 |
| hostname | string | 主机域名，如 server-001.hismartlab.cn |
| owner | string | 负责人姓名 |
| model | string | 服务器型号（Dell R750, HP DL388, Huawei 2288H, Dell R740, Lenovo SR650, Lenovo SR860） |
| location1 | string | 所在机房（A/B/C/D/E 机房） |
| location2 | string | 所在机柜 |

**mod_detail** (维度表 — 指标定义)

| 字段 | 类型 | 说明 |
|------|------|------|
| mod **(PK)** | string | 指标编码，如 cpu_user, sda_read |
| type | string | 指标类型：`disk` 或 `pref` |
| desc | string | 指标中文描述 |
| unit | string | 单位（%, MB, req/s, sectors/s, ms, MB/s, pkt/s 等） |
| tag | string | 指标分类标签（11 种） |

**disk_tsar / pref_tsar** (事实表 — 监控数据)

| 字段 | 类型 | 说明 |
|------|------|------|
| ts | bigint | Unix 时间戳（**毫秒级**） |
| hostid **(FK)** | string | 外键 → host_detail.hostid |
| type | string | 数据来源类型：`disk` 或 `pref` |
| mod **(FK)** | string | 外键 → mod_detail.mod |
| value | float | 监控数值 |
| tag | string | 指标分类标签 |

---

## 三、时间戳解析

### 方法

原始数据中 `ts` 字段为 **Unix 毫秒时间戳**（如 `1782835200000`），使用 Python pandas 解析：

```python
df['dt'] = pd.to_datetime(df['ts'], unit='ms')
```

### 转换示例

| 原始 ts | 转换后时间 (UTC) |
|---------|------------------|
| 1782835200000 | 2026-06-30 16:00:00 |
| 1782835500000 | 2026-06-30 16:05:00 |
| 1782835800000 | 2026-06-30 16:10:00 |

> **注意：** 原始时间戳解析为 UTC 时间。若转换为北京时间 (UTC+8)，则 `1782835200000` 对应 **2026-07-01 00:00:00 CST**，与预期数据起始日期 "2026-07-01" 一致。

### 时间范围

| 表 | 起始时间 | 结束时间 | 跨度 |
|----|---------|---------|------|
| disk_tsar | 2026-06-30 16:00:00 (UTC) | 2026-08-11 07:55:00 (UTC) | **41 天 15 小时 55 分** |
| pref_tsar | 2026-06-30 16:00:00 (UTC) | 2026-07-07 15:00:00 (UTC) | **6 天 23 小时** |

**重叠时间窗口：** 2026-06-30 16:00 ~ 2026-07-07 15:00（约 7 天）  
**disk_tsar 额外覆盖：** 2026-07-07 15:00 ~ 2026-08-11 07:55（约 34.7 天，仅磁盘数据）

### 采样间隔

| 表 | 采样间隔 | 说明 |
|----|---------|------|
| disk_tsar | **1,195 分钟** (~19.9 小时) | 稀疏采样，每个 (hostid, mod) 组合约 7 条/40天 |
| pref_tsar | **60 分钟** (1 小时) | 规整采样，每个 (hostid, mod) 组合 每小时 1 条 |

---

## 四、按小时汇总

### 方法

对时序数据按 `(hostid, type, mod, tag, hour_bucket)` 分组，计算：

| 聚合指标 | 含义 |
|---------|------|
| `avg_value` | 该小时内的平均值 |
| `max_value` | 该小时内的最大值 |
| `min_value` | 该小时内的最小值 |
| `sample_count` | 该小时内的分钟级采样条数 |

**注意**：当前数据采样间隔较大（disk_tsar 约 20 小时一条，pref_tsar 约 1 小时一条），因此大部分小时桶内 `sample_count = 1`，`avg = max = min`。

```python
df['hour_bucket'] = df['dt'].dt.floor('h')
grouped = df.groupby(['hostid', 'type', 'mod', 'tag', 'hour_bucket']).agg(
    avg_value   = ('value', 'mean'),
    max_value   = ('value', 'max'),
    min_value   = ('value', 'min'),
    sample_count = ('value', 'count'),
)
```

### 汇总结果

| 表 | 原始行数 | 按小时汇总后行数 |
|----|---------|----------------|
| disk_tsar | 12,000 | **11,896** (部分小时桶被合并) |
| pref_tsar | 67,200 | **67,200** (每个采样正好落在不同小时内，行数不变) |

### disk_tsar 按小时汇总示例

| hostid | type | mod | tag | hour_bucket | avg_value | max_value | min_value | sample_count |
|--------|------|-----|-----|-------------|-----------|-----------|-----------|--------------|
| host001 | disk | sda_avgrq | disk_other_metric | 2026-07-04 05:00 | 45.98 | 45.98 | 45.98 | 1 |
| host001 | disk | sda_avgrq | disk_other_metric | 2026-07-05 01:00 | 226.27 | 226.27 | 226.27 | 1 |
| host001 | disk | sda_avgrq | disk_other_metric | 2026-07-11 18:00 | 300.60 | 300.60 | 300.60 | 1 |

### pref_tsar 按小时汇总示例

| hostid | type | mod | tag | hour_bucket | avg_value | max_value | min_value | sample_count |
|--------|------|-----|-----|-------------|-----------|-----------|-----------|--------------|
| host001 | pref | cpu_idle | cpu_percent | 2026-06-30 16:00 | 68.84 | 68.84 | 68.84 | 1 |
| host001 | pref | cpu_idle | cpu_percent | 2026-06-30 17:00 | 93.71 | 93.71 | 93.71 | 1 |
| host001 | pref | cpu_idle | cpu_percent | 2026-06-30 18:00 | 83.52 | 83.52 | 83.52 | 1 |

---

## 五、主机分布

共 20 台主机 (host001 ~ host020)，分布在 5 个机房、6 种服务器型号。

### 每台主机记录数

**pref_tsar：** 每台主机均匀分布，各 3,360 条（20 指标 × 168 小时 = 3,360）

**disk_tsar：** 分布略有差异，范围 557 ~ 663 条，top 5：
- host003: 663 条
- host005: 658 条
- host019: 652 条
- host013: 642 条
- host018: 625 条

---

## 六、监控指标分类

### 磁盘指标 (type=disk，35 个)

5 块磁盘 (sda~sde) × 7 个指标：

| 指标族 | 示例 | 单位 | tag |
|--------|------|------|-----|
| 合并读请求 (rqm) | sda_rqm | req/s | disk_rqm_per_sec |
| 读扇区数 (read) | sda_read | sectors/s | disk_rw_sectors |
| 写扇区数 (write) | sda_write | sectors/s | disk_rw_sectors |
| 平均请求大小 (avgrq) | sda_avgrq | sectors | disk_other_metric |
| 平均 I/O 等待 (await) | sda_await | ms | disk_latency_ms |
| 磁盘利用率 (util) | sda_util | % | disk_util_percent |
| 平均服务时间 (svctm) | sda_svctm | ms | disk_latency_ms |

### 性能指标 (type=pref，20 个)

| 指标族 | 指标 | 单位 | tag |
|--------|------|------|-----|
| CPU | cpu_user, cpu_sys, cpu_wait, cpu_idle, cpu_usage | % | cpu_percent |
| 内存 | mem_used, mem_free, mem_buff, mem_cache, mem_swap | MB | mem_metric |
| 网络 | net_in, net_out | MB/s | net_speed_mb |
| 网络 | net_pktin, net_pktout | pkt/s | net_packets |
| 负载 | load1, load5, load15 | - | load_average |
| 进程 | proc_run, proc_block, proc_total | 个 | proc_count |

---

## 七、产出文件

| 文件 | 说明 |
|------|------|
| [analysis.py](analysis.py) | 完整分析脚本 |
| [er_diagram.png](er_diagram.png) | ER 关系图 (PNG) |
| [disk_tsar_hourly.csv](disk_tsar_hourly.csv) | 磁盘数据按小时汇总表 |
| [pref_tsar_hourly.csv](pref_tsar_hourly.csv) | 性能数据按小时汇总表 |
| 本文件 | 综合分析报告 |

---

## 八、关键结论

1. **数据模型**：星型模型，`host_detail` 和 `mod_detail` 为两个维度表，`disk_tsar` 和 `pref_tsar` 为两张事实表，通过 `hostid` 和 `mod` 连接，通过 `type` 字段做逻辑分区。

2. **时间戳**：`ts` 字段为毫秒级 Unix 时间戳，原始值为 UTC 时间。UTC 2026-06-30 16:00 对应北京时间 2026-07-01 00:00。disk_tsar 覆盖约 42 天，pref_tsar 覆盖约 7 天，两者有约 7 天重叠窗口。

3. **采样频率**：pref_tsar 按小时采样（1 条/小时），disk_tsar 为稀疏采样（~20 小时/条）。当前数据中每小时桶内通常只有 1 条记录，因此 avg/max/min 三者相等。若要体现真正的分钟级波动，需要更高频率的原始采集数据。

4. **适用场景**：pref_tsar 适合做逐小时趋势分析（CPU、内存、负载等）；disk_tsar 适合做磁盘性能的日级/周级趋势分析。两张表可通过 `hostid` 在时间维度上 JOIN，做主机级别的综合诊断。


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
