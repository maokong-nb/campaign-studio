# FDE 企业私有化部署与运维手册 (Deployment & Ops Runbook)

## 1. 容器化与 Kubernetes 部署
```bash
docker build -t campaign-studio:latest .
kubectl apply -f k8s/deployment.yaml
kubectl rollout status deployment/campaign-studio
```

## 2. LangGraph 检查点与 HITL 运维
- **工作台入口**：`/rsi`（5 节点 LangGraph 治理台）、`/`（活动编辑器）、`/live`（消费者核销页）。
- **检查点恢复**：`SqliteSaver` 持久化每次 `propose` 的中间权重与 A/B 试验状态；可通过 `GET /api/agent/evolve/history` 审计历史版本与 `recoverTimeout` 演化轨迹。
- **回归门禁**：上线前必须通过 `python -m pytest -q server/test_api.py server/agent_test.py server/test_langgraph_evolve.py`（32 passed）。
