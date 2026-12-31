# EasyQuickAIERP

一套给多个团队用的网页运营系统：亚马逊采集、沃尔玛运营、eBay 放在一起，只有一个数据库。人在页面上点，系统马上去做，做了什么都查得到。

## 从这里看起

- **[开发方案](./docs/plan/README.md)**：要做成什么、先做什么后做什么、每一步怎么做、现在做到哪一步。
- [写代码的规矩](./docs/rules.md)

旧程序在 `WalmartAPI-Contral` 和 `amazon-scraper-v4` 里，还在每天跑。新系统把它们今天做的事全部重写完，和旧系统每天对照，再一次换过去。换之前，新系统对真店只读。

- 旧系统的每一样去哪：[docs/plan/12-coverage.md](./docs/plan/12-coverage.md)
- 怎么对照、怎么演练、怎么换、怎么退回：[docs/plan/13-cutover.md](./docs/plan/13-cutover.md)

## 旧方案

下面是 2026 年 8 月到 10 月写的，只当参考。和 `docs/plan` 不一样的，以 `docs/plan` 为准。哪些沿用、哪些不用，写在 [docs/plan/08-old-plan.md](./docs/plan/08-old-plan.md)。

- [阶段 0 业务建模](./docs/00-business-modeling/README.md)
- [阶段 1 ERP 地基](./docs/01-foundation/README.md)
- [V1 范围和验收](./docs/product-planning/README.md)
