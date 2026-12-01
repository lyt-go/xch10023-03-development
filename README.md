# 流转 · 投递中心

接收投递请求，分配可过期的执行租约并核对完成回执。

运行 `make setup` 安装依赖，`make run` 启动服务。OpenAPI 规范位于 `/openapi.json`，交互式接口文档位于 `/docs`。运行 `make test` 检查服务契约。

```sh
curl http://127.0.0.1:8000/api/health
curl -X POST http://127.0.0.1:8000/api/dispatch/jobs -H 'Content-Type: application/json' -d '{"reference":"RADIO-017","message":"发送排期"}'
curl -X POST http://127.0.0.1:8000/api/dispatch/claim -H 'Content-Type: application/json' -d '{"worker":"node-01"}'
curl http://127.0.0.1:8000/api/dispatch/jobs
```

用领取响应中的 `id` 与 `token` 向 `POST /api/dispatch/jobs/{id}/ack` 发送完成回执。租约有效期为 60 秒。重复投递相同编号及内容会返回原记录，编号冲突或租约失效返回 HTTP 409。数据保存在 `backend/runtime/`。`POST /api/intake/{模块}` 按各模块的字段契约登记资料。

重投计划的值班额度回执位于 `/api/retry-quota`：每个原始编号一本账，把已执行、执行中和可用次数分开。`POST /plans` 登记限额，`POST /{编号}/applications` 受理尝试申请（按受理时的当前上限取得资格），`POST /{编号}/applications/{申请号}/issue` 开工签发，`POST /{编号}/applications/{申请号}/settle` 结算回执（迟到回执也算已执行），`POST /{编号}/limit` 更正限额（不影响已取得的资格），`POST /{编号}/confirm` 从提醒确认重投并把待办同步回原计划，`POST /{编号}/remind` 生成附值班额度回执的投递提醒，`GET /{编号}/receipts/{回执编号}` 供两班核对。值班更换不重置配额，新请求不能按旧余量重复领取。
