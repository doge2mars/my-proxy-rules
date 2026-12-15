#!/usr/bin/env python3
"""
构建 AdGuard Home 合并拦截列表 adguard/AdGuardHome.txt

源（精简版，2026-12-15 定）:
  1. AdGuard DNS filter  —— 国际广告/跟踪主力
  2. anti-AD             —— 国内广告/跟踪主力
  3. AdAway              —— 移动端广告（hosts 格式，约 1/4 是独有域名，保留）
  4. 不翻车 A 级          —— 手机运营商/厂商遥测上报（纯统计类，352 条）
  5. adguard/custom_block.txt —— 个人自定义拦截
  6. adguard/custom_allow.txt —— 个人自定义放行（误杀时往这里加）

已弃用源（2026-12-15 重叠实测，见 adguard/README.md）:
  - EasyList: DNS 有效 47543 条中 47541 条已被上面覆盖（100%），
    另有 20325 条浏览器专用规则 DNS 层用不了。独有的 2 条已抄进 custom_block。

处理规则:
  - 只保留 DNS 层能生效的规则: ||域名^ / @@||域名^，修饰符只认 $important
  - 元素隐藏、路径匹配、$domain= 等浏览器专用规则一律丢弃并计数
  - 精确去重 + 子域名压缩（父域名已拦，子域名规则冗余，删）
  - 任一源拉取失败或条数异常 -> 终止，绝不覆盖已有成品
  - 成品总条数比上一版跌超 10% -> 终止（防上游悄悄变空）
"""
import re
import ssl
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
ADGUARD_DIR = BASE_DIR / "adguard"
CUSTOM_BLOCK = ADGUARD_DIR / "custom_block.txt"
CUSTOM_ALLOW = ADGUARD_DIR / "custom_allow.txt"
OUTPUT_FILE = ADGUARD_DIR / "AdGuardHome.txt"
TEMP_FILE = ADGUARD_DIR / "AdGuardHome.txt.tmp"

# name -> (url, 最低有效条数下限，低于此判定源异常)
SOURCES = {
    "AdGuard DNS filter": (
        "https://adguardteam.github.io/HostlistsRegistry/assets/filter_1.txt",
        100_000,
    ),
    "anti-AD": ("https://anti-ad.net/adguard.txt", 50_000),
    "AdAway": (
        "https://adguardteam.github.io/HostlistsRegistry/assets/filter_2.txt",
        3_000,
    ),
    "bufanche A (手机遥测)": (
        "https://bufanche.com/downloads/privacy-blocklist/adguard-A.txt",
        200,
    ),
}

# ||domain^ 或 @@||domain^，可带 $important
RULE_RE = re.compile(
    r"^(@@)?\|\|([a-z0-9_\-\.\*]+)\^(?:\$(important))?$", re.IGNORECASE
)
DOMAIN_RE = re.compile(
    r"^(?=.{1,253}$)([a-z0-9]([a-z0-9\-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$"
)
# 绝不允许整段拦的公共后缀（防上游混入 ||com^ 这类灾难规则）
PUBLIC_SUFFIX_DENY = {
    "com", "net", "org", "cn", "com.cn", "net.cn", "org.cn", "gov.cn",
    "edu.cn", "co", "io", "me", "tv", "cc", "top", "xyz", "site",
    "github.io", "githubusercontent.com",
}
# 成品里绝不能被拦的抽查域名
SANITY_MUST_PASS = ["baidu.com", "www.baidu.com", "google.com",
                    "github.com", "apple.com", "qq.com", "taobao.com"]
# 成品里必须被拦的抽查域名（运营商上报）
SANITY_MUST_BLOCK = ["a.fxltsbl.com", "zzhc.vnet.cn", "dm.wo.com.cn"]


def fetch(name, url):
    print(f"[*] 拉取 [{name}]: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        try:
            resp_ctx = urllib.request.urlopen(req, timeout=60)
        except ssl.SSLCertVerificationError:
            print(f"    [!] 本地缺根证书，临时降级重试 [{name}]")
            ctx = ssl._create_unverified_context()
            resp_ctx = urllib.request.urlopen(req, context=ctx, timeout=60)
        with resp_ctx as resp:
            if resp.status != 200:
                raise RuntimeError(f"HTTP {resp.status}")
            text = resp.read().decode("utf-8", errors="replace")
    except Exception as e:
        print(f"[x] 拉取 [{name}] 失败: {e}", file=sys.stderr)
        raise
    lines = text.splitlines()
    print(f"    -> 原始 {len(lines)} 行")
    return lines


def parse_rules(lines):
    """返回 (block_domains, allow_domains, important_blocks,
             important_allows, dropped_count)"""
    block, allow, imp_block, imp_allow = set(), set(), set(), set()
    dropped = 0
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith(("!", "#", "[")):
            continue
        m = RULE_RE.match(line)
        if not m:
            # hosts 格式: 0.0.0.0 domain（AdAway）。转成 ||domain^ 会连子域名
            # 一起拦，比 hosts 原义略宽；这类域名本身就是广告域名，可接受。
            hm = re.match(r"^(?:0\.0\.0\.0|127\.0\.0\.1)\s+"
                          r"([a-z0-9\-\.]+)$", line, re.IGNORECASE)
            if hm and DOMAIN_RE.match(hm.group(1).lower()):
                block.add(hm.group(1).lower())
            else:
                dropped += 1
            continue
        is_allow, domain, important = m.group(1), m.group(2).lower(), m.group(3)
        domain = domain.strip(".")
        if "*" in domain or not DOMAIN_RE.match(domain):
            dropped += 1
            continue
        if domain in PUBLIC_SUFFIX_DENY:
            print(f"    [!] 丢弃危险公共后缀规则: {line}")
            dropped += 1
            continue
        if is_allow:
            (imp_allow if important else allow).add(domain)
        else:
            (imp_block if important else block).add(domain)
    return block, allow, imp_block, imp_allow, dropped


def load_custom(path, expect_allow):
    if not path.exists():
        raise FileNotFoundError(f"自定义文件不存在: {path}")
    lines = path.read_text(encoding="utf-8").splitlines()
    block, allow, imp_block, imp_allow, dropped = parse_rules(lines)
    if dropped:
        print(f"    [!] {path.name} 有 {dropped} 行格式不认，已忽略")
    # 自定义一律按 $important 处理，保证压过上游
    if expect_allow:
        return allow | imp_allow
    return block | imp_block


def compress(domains):
    """父域名在集合里时，子域名冗余，删。返回 (保留集, 删除数)"""
    kept = set()
    removed = 0
    for d in sorted(domains, key=lambda x: x.count(".")):
        parts = d.split(".")
        parents = [".".join(parts[i:]) for i in range(1, len(parts) - 1)]
        if any(p in kept for p in parents):
            removed += 1
        else:
            kept.add(d)
    return kept, removed


def is_covered(domain, domain_set):
    parts = domain.split(".")
    return any(".".join(parts[i:]) in domain_set
               for i in range(len(parts) - 1))


def main():
    stats = {}
    block, allow, imp_block, imp_allow = set(), set(), set(), set()

    for name, (url, min_rules) in SOURCES.items():
        try:
            lines = fetch(name, url)
        except Exception:
            print("[x] 管线终止: 上游异常，放弃更新以保护成品", file=sys.stderr)
            sys.exit(1)
        b, a, ib, ia, dropped = parse_rules(lines)
        valid = len(b) + len(a) + len(ib) + len(ia)
        stats[name] = (valid, dropped)
        print(f"    -> DNS 有效 {valid} 条，丢弃非 DNS 规则 {dropped} 条")
        if valid < min_rules:
            print(f"[x] [{name}] 有效条数 {valid} 低于下限 {min_rules}，"
                  f"判定源异常，终止", file=sys.stderr)
            sys.exit(1)
        block |= b
        allow |= a
        imp_block |= ib
        imp_allow |= ia

    # 自定义：拦截/放行都升为 $important
    try:
        custom_block = load_custom(CUSTOM_BLOCK, expect_allow=False)
        custom_allow = load_custom(CUSTOM_ALLOW, expect_allow=True)
    except Exception as e:
        print(f"[x] 读取自定义规则失败: {e}", file=sys.stderr)
        sys.exit(1)
    stats["custom_block"] = (len(custom_block), 0)
    stats["custom_allow"] = (len(custom_allow), 0)
    imp_block |= custom_block
    imp_allow |= custom_allow

    # 普通拦截若已被普通放行覆盖则无意义，但保留无害；只做同类压缩
    block, rm_b = compress(block)
    allow, rm_a = compress(allow)
    imp_block, rm_ib = compress(imp_block)
    imp_allow, rm_ia = compress(imp_allow)
    print(f"[*] 子域名压缩删除: 拦截 {rm_b}，放行 {rm_a}，"
          f"重要拦截 {rm_ib}，重要放行 {rm_ia}")

    rules = (
        [f"||{d}^" for d in block]
        + [f"@@||{d}^" for d in allow]
        + [f"||{d}^$important" for d in imp_block]
        + [f"@@||{d}^$important" for d in imp_allow]
    )
    rules = sorted(set(rules))

    # 抽查
    effective_block = block | imp_block
    for d in SANITY_MUST_BLOCK:
        if not is_covered(d, effective_block):
            print(f"[x] 抽查失败: {d} 应被拦却不在表里", file=sys.stderr)
            sys.exit(1)
    for d in SANITY_MUST_PASS:
        if is_covered(d, effective_block) and not is_covered(d, imp_allow):
            print(f"[x] 抽查失败: {d} 被误拦", file=sys.stderr)
            sys.exit(1)
    print("[*] 抽查通过: 运营商上报域名在表内，常用域名未被误拦")

    # 跌幅保险
    if OUTPUT_FILE.exists():
        old_count = sum(
            1 for ln in OUTPUT_FILE.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.startswith("!")
        )
        if old_count and len(rules) < old_count * 0.9:
            print(f"[x] 新表 {len(rules)} 条比旧表 {old_count} 条跌超 10%，"
                  f"终止以保护成品", file=sys.stderr)
            sys.exit(1)

    bj = datetime.now(timezone(timedelta(hours=8))).strftime(
        "%Y-%m-%d %H:%M:%S (UTC+8)")
    header = [
        "!",
        "! Title: doge2mars AdGuard Home 合并拦截列表",
        "! Description: AdGuard DNS filter + anti-AD + AdAway + 不翻车A级(手机遥测)"
        " + 个人自定义，去重并压缩子域名",
        f"! Last modified: {bj}",
        f"! Rules: {len(rules)}",
        "! Homepage: https://github.com/doge2mars/my-proxy-rules",
        "! License: 各上游源许可见 adguard/README.md（合并表按 GPL-3.0 提供）",
        "!",
    ]
    for name, (valid, dropped) in stats.items():
        header.append(f"! Source {name}: DNS 有效 {valid} 条"
                      f"（丢弃非 DNS 规则 {dropped} 条）")
    header.append("!")

    ADGUARD_DIR.mkdir(parents=True, exist_ok=True)
    TEMP_FILE.write_text("\n".join(header + rules) + "\n", encoding="utf-8")
    TEMP_FILE.replace(OUTPUT_FILE)
    print(f"[+] 完成: {len(rules)} 条已写入 {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
