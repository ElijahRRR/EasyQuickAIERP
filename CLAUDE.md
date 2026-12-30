# EasyQuickAIERP

多团队的运营系统：亚马逊采集、沃尔玛运营、eBay，一个数据库，一套网页。

- 方案和先后顺序：`docs/plan/README.md`。现在做到哪一步看里面的表。
- 写代码的规矩：`docs/rules.md`，先读。
- `docs/00-business-modeling`、`docs/01-foundation`、`docs/product-planning` 是旧方案，只当参考。和 `docs/plan` 不一样的，以 `docs/plan` 为准。
- 旧程序在 `WalmartAPI-Contral` 和 `amazon-scraper-v4`，正在生产上跑，只读，不改。

```bash
./dev setup    # 建库、生成密钥、建账号
./dev demo     # 虚构数据加假的沃尔玛
./dev start    # 启动
./dev check    # 格式、类型、依赖方向、测试
```

最容易犯的四个错：

1. 没采到当成 0。空和 0 是两件事。
2. 用管理员账号测团队隔离。要用程序账号（`eqe_app` 组里的 `<库名>_app`）。
3. 在 `api/` 里写业务，或者绕过 `core/db.py` 自己连数据库。
4. 把真实店名、地址、密钥写进仓库。这个仓库是公开的。

合并只由用户决定。
