# 正式启动前的后续步骤

## 当前状态

公共链接版本的代码、数据库结构和服务端测试已完成。当前服务已启动并通过空活动接口检查，数据库中没有活动，管理员密码已设置并通过实际登录验证。

抽签逻辑、管理操作和测试范围请先阅读 `README.md`；实施状态见 `PROGRESS.md`。

## 1. 设置管理员密码（已完成）

```bash
cd /home/pi/chosenone
read -rsp "请输入新的管理员密码（至少12位）: " CHOSENONE_ADMIN_PASSWORD
echo
export CHOSENONE_ADMIN_PASSWORD
.venv/bin/flask --app app init-admin
unset CHOSENONE_ADMIN_PASSWORD
```

看到“管理员密码已设置”后继续。不要把密码写进代码、文档或命令历史中。

## 2. 服务启动检查（已完成）

```bash
systemctl --user restart chosenone.service
systemctl --user --no-pager status chosenone.service
curl http://127.0.0.1:8000/api/board
```

没有活动时，接口应返回：

```json
{"status":"empty","total":25,"drawn_count":0}
```

页面地址：

- 公共抽签：`http://192.168.3.99:8000/draw`
- 投屏：`http://192.168.3.99:8000/board`
- 管理后台：`http://192.168.3.99:8000/admin`

## 3. 正式使用前的人工检查

自动化测试已覆盖服务端完整流程，但本机无界面浏览器验证未完成，因此启动后应人工检查实际设备：

1. 登录后台，录入 25 个测试姓名并创建活动。
2. 点击“复制公共链接”，确认剪贴板内容以 `/draw` 结尾，且所有人只使用这一个链接。
3. 用手机打开公共链接，确认姓名下拉框和按钮可用；只打开或刷新页面不能产生结果。
4. 选择姓名并抽签，确认姓名、组别和时间显示正确；刷新后结果不变。
5. 点击“为下一位抽签”，确认数据库结果仍保留，已抽姓名显示“已抽签”并禁用。
6. 打开投屏，确认进度显示 `1/25` 等实际人数，不出现 `${data.total}`，各组成员会动态增加。
7. 检查暂停、恢复、当前结果 CSV 和完成后的审计 JSON。
8. 测试结束后导出需要保留的数据，再在后台输入 `RESET` 清除测试活动。

完整的并发、25 人分组和审计校验已由隔离自动化测试通过，无需在正式数据库中反复制造并发测试数据。

## 4. 日常维护

```bash
systemctl --user restart chosenone.service
systemctl --user stop chosenone.service
systemctl --user start chosenone.service
systemctl --user --no-pager status chosenone.service
```

旧版备份位于 `/home/pi/chosenone/backups/pre-shared-20261209-181058`。除非明确需要回退旧版，不要覆盖当前文件。
