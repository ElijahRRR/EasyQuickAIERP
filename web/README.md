# 网页

底子是 [Art Design Pro](https://github.com/Daymychen/art-design-pro)（MIT，许可见 `LICENSE`），去掉了演示页面和用不到的部件，换上认可的样式。

平时不用单独管它：在仓库根目录跑 `./dev start`，会自动装依赖、打包，由后台一起送出来。

改页面时，先在根目录跑 `./dev demo`，再在这里：

```
npx pnpm@10 install
npm run dev      # 打开 http://127.0.0.1:3006，改了马上看到
npm run check    # 打包、类型、规范
```

后台端口不是 8000 时，改 `.env.development`。

## 东西在哪

| 内容 | 位置 |
|---|---|
| 颜色、间距、圆角、字号 | `src/assets/styles/custom/tokens.css` |
| 主色（还要同时改这里） | `src/config/index.ts` 的 `systemMainColor` 第一个 |
| 菜单和页面 | `src/router/modules/index.ts`，做好一页加一页 |
| 状态的写法和颜色 | `src/components/business/status-tag/statuses.ts` |
| 列表页、筛选、侧边详情、完整详情页、关键数字、操作记录 | `src/components/business/` |
| 接口 | `src/api/`，类型照着 `server/api/` 写，两边一起改 |
| 请求、报错、登录过期 | `src/utils/http/` |
| 谁在用、能不能改、选了哪个团队 | `src/store/modules/user.ts`、`scope.ts` |
| 有事在跑时自动刷新 | `src/hooks/core/usePoll.ts` |

## 规矩

- 没有数据和 0 是两件事。没拉完写“拉完才知道”，不写 0。
- 后台给的 `message` 直接显示，不在页面里另编一句。
- 按钮按身份藏起来只是好看，真正拦的是后台。
- 还没做的功能，页面上不放按钮，也不放假数字。
