> **旧方案，只当参考。** 2026-12-29 起以 [docs/plan](../plan/README.md) 为准，哪些沿用、哪些不用见 [08-old-plan.md](../plan/08-old-plan.md)。

# EasyQuickAIERP 产品规划

> 当前交付：V1 范围与分期提案 v0.1 · 2026-10-22  
> 本目录是跨建设阶段的产品交付规划，不新增或重排建设阶段。

## 阅读入口

| 文档 | 用途 | 状态 |
|---|---|---|
| [V1 功能范围与优先级](./01-v1-scope-and-priorities.md) | 必做、后补、未来阶段；独立能力与团队流程；MVP 分期；范围边界与待确认项 | v0.1，分期提案待确认 |
| [V1 交付与验收门槛](./02-v1-delivery-and-acceptance.md) | 每期交付证据、关键场景、上线阻断条件 | v0.1，与范围提案配套 |

业务依据仍是[阶段 0 基线](../00-business-modeling/README.md)、[阶段 1 地基](../01-foundation/README.md)、[Walmart 能力规格](../01-foundation/08-walmart-platform-capability-spec.md)和[正式业务动作清单](../01-foundation/09-business-operation-catalog.md)。本目录只安排已确认能力如何交付，不替代这些业务规则。

建设路线保持：**0 业务建模 → 1 地基 → 2 基础运营 → 3 业务流程 → 4 Workflow → 5 Open API + 外部 AI → 6 内置 AI**。

PostgreSQL schema 由开发团队继续推进。本轮不设计数据库表、不编辑业务代码、不实现 UI。范围确认后再编写页面与菜单、页面动作、详细权限矩阵、完整验收用例和当前 Team Workflow Template。
