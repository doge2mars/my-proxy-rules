# AdGuard Home 合并拦截列表

一张表替代原来 AdGuard Home 里的 4 张表，每天自动合并去重。

## 在 AdGuard Home 里添加

过滤器 → DNS 封锁列表 → 添加封锁列表，填：

```
https://raw.githubusercontent.com/doge2mars/my-proxy-rules/main/adguard/AdGuardHome.txt
```

路由器直连 GitHub 抽风时可用镜像（缓存可能滞后数小时）：

```
https://cdn.jsdelivr.net/gh/doge2mars/my-proxy-rules@main/adguard/AdGuardHome.txt
```

添加后把旧的 AdAway / AdGuard DNS filter / anti-AD / EasyList 四张表
先禁用观察一周，没问题再删除（禁用保留可一键回滚）。

## 来源与取舍（2026-12-15 实测）

| 源 | DNS 有效条数 | 说明 |
|---|---|---|
| AdGuard DNS filter | 205,040 | 国际广告/跟踪主力 |
| anti-AD | 101,332 | 与上表重叠 76%，独有约 2.4 万条国内域名，保留 |
| AdAway | 6,540 | 与合并表重叠 75%，独有 1,616 条移动端广告域名，保留 |
| 不翻车 A 级 | 352 | 手机运营商/厂商遥测上报；仅 21% 被上表覆盖，新增 278 条 |
| custom_block / custom_allow | 个人 | 见下 |

弃用 EasyList：原始 81,742 行里 DNS 层能生效的 47,543 条，
其中 47,541 条（100%）已被上表覆盖；另有 20,325 条是浏览器
元素隐藏/路径规则，DNS 层用不了。独有的 2 条已抄进 custom_block.txt。

不翻车 B 级（1,379 条）未合并：按域名关键词粗分等级，
拦了可能坏推送、云同步、输入法联想。只取 A 级纯遥测部分。

合并后成品约 23 万条（四源原始合计约 31 万条，去重+子域名压缩后）。

## 自定义

- 拦某个域名：往 `custom_block.txt` 加一行 `||域名^`
- 误杀放行：往 `custom_allow.txt` 加一行 `@@||域名^`
- 提交后 GitHub Actions 自动重建成品；自定义规则自动带 `$important`，
  能压过上游的相反规则。AdGuard Home 那边等它下次更新列表即生效
  （或手动点一次检查更新）。

## 构建与保险

`update_adguard.py`（仓库根目录），每天北京时间 04:10 由
`.github/workflows/update_adguard.yml` 运行，也可手动触发。

- 只保留 DNS 层规则 `||域名^` / `@@||域名^`，其余丢弃并计数
- 任一源拉取失败或条数低于下限 → 终止，不覆盖成品
- 成品比上一版跌超 10% → 终止
- 抽查：运营商上报域名必须在表内，常用域名不得被误拦

## 许可与出处

- AdGuard DNS filter / AdAway：AdGuard HostlistsRegistry
  https://github.com/AdguardTeam/HostlistsRegistry
- anti-AD：https://anti-ad.net （https://github.com/privacy-protection-tools/anti-AD）
- 不翻车 A 级：https://bufanche.com/guides/openwrt-block-phone-telemetry/
  （含 HaGeZi native tracker 条目，GPL-3.0）
- 合并成品按 GPL-3.0 提供，各源权利归原作者。
