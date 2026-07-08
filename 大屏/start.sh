#!/bin/bash
cd "$(dirname "$0")"
echo "============================================"
echo "  运维监控大屏数据服务"
echo "  访问地址: http://localhost:8765"
echo "  按 Ctrl+C 停止服务"
echo "============================================"
echo ""
uvicorn server:app --host 127.0.0.1 --port 8765
