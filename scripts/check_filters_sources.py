import os
import re
from datetime import datetime
from urllib.parse import urlparse

import requests

# Список точных правил для поиска (используется, если нет файла check_filters.txt)
DEFAULT_TARGET_RULES = {
    "||example.com^",
    "||ads.example.org^$third-party",
    "example.com##.ad-banner",
}

LOCAL_TARGET_FILES = [
    "ads_list.txt",
    "ads_list_extended.txt",
    "ads_list_extended_plus.txt",
    "ads_list_rws.txt",
]

def load_target_rules(target_file="check_filters.txt"):
    """Загружает точные правила из файла (если есть) или берет DEFAULT_TARGET_RULES."""
    if not os.path.exists(target_file):
        return {r.strip() for r in DEFAULT_TARGET_RULES if r.strip()}

    targets = set()
    with open(target_file, "r", encoding="utf-8-sig") as f:
        for raw in f:
            rule = raw.lstrip("\ufeff").strip()
            if not rule or rule.lower().startswith("[adblock plus"):
                continue
            if rule.startswith("!") or rule.startswith("!!"):
                continue
            if rule.startswith("#") and "#" not in rule[1:4]:
                continue
            if "  # " in rule:
                rule = rule.split("  # ", 1)[0].rstrip()
            if rule:
                targets.add(rule)
    return targets


def load_exceptions(exc_file="filters_exceptions.dat"):
    exceptions = {"check_": set(), "regex": []}
    if not os.path.exists(exc_file):
        return exceptions
    try:
        with open(exc_file, "r", encoding="utf-8-sig") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or line.startswith("!"):
                    continue
                if line.startswith("r/") and line.endswith("/"):
                    try:
                        exceptions["regex"].append(re.compile(line[2:-1]))
                    except re.error:
                        continue
                else:
                    exceptions["check_"].add(line)
    except Exception:
        pass
    return exceptions


def is_exception(rule, exceptions):
    if not rule or not exceptions:
        return False
    if rule in exceptions.get("check_", ()):
        return True
    for pat in exceptions.get("regex", ()):
        if pat.search(rule):
            return True
    return False


def get_proxies():
    proxies = None
    proxy_file = "socks5_proxy.configs"
    use_proxy_auto = True
    if os.path.exists(proxy_file):
        try:
            with open(proxy_file, "r", encoding="utf-8") as pf:
                addr = pf.readline().strip()
                if addr:
                    if addr.lower() == "net":
                        use_proxy_auto = False
                    else:
                        print(f"🌐 Выбран socks5-прокси: {addr}")
                        proxies = {
                            "http": f"socks5h://{addr}",
                            "https": f"socks5h://{addr}",
                        }
        except Exception:
            pass

    if not proxies and use_proxy_auto:
        if input("🌐 Использовать SOCKS5? (y/n): ").lower() == "y":
            addr = input("⚙️  Введите адрес (например: 127.0.0.1:3401): ").strip()
            if not addr:
                addr = "127.0.0.1:3401"
            proxies = {"http": f"socks5h://{addr}", "https": f"socks5h://{addr}"}
    return proxies


def load_sources(filename="filters_sources.txt"):
    sources = []
    with open(filename, "r", encoding="utf-8-sig") as f:
        for raw in f:
            src = raw.strip()
            if not src:
                continue
            if src.startswith("#") or src.startswith("!"):
                continue

            if "=" in src:
                url, name = src.split("=", 1)
            else:
                url = src
                name = os.path.basename(urlparse(url).path)

            sources.append((url.strip(), name.strip()))
    return sources


def iter_source_lines(url, proxies):
    if url.startswith(("http://", "https://")):
        headers = {
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36"
        }
        with requests.get(
            url, headers=headers, proxies=proxies, timeout=60, stream=True
        ) as resp:
            resp.raise_for_status()
            for raw_line in resp.iter_lines():
                if raw_line is not None:
                    yield raw_line.decode("utf-8", errors="ignore")
    else:
        if not os.path.exists(url):
            raise FileNotFoundError(f"Источник не найден: {url}")
        with open(url, "r", encoding="utf-8-sig", errors="ignore") as f:
            for line in f:
                yield line


def clean_rule(raw_line):
    """Очистка строки ровно по правилам filters_collector.py."""
    rule = raw_line.lstrip("\ufeff").strip()
    if not rule or rule.lower().startswith("[adblock plus"):
        return None
    if rule.startswith("!") or rule.startswith("!!"):
        return None
    if rule.startswith("#") and "#" not in rule[1:4]:
        return None
    if "  # " in rule:
        rule = rule.split("  # ", 1)[0].rstrip()
    return rule or None


def check_source_check_(url, name, target_rules, exceptions, proxies):
    rules_count = 0
    excluded_total = 0
    check__hits = set()
    check__excluded_hits = set()
    error = None

    try:
        for raw_line in iter_source_lines(url, proxies):
            rule = clean_rule(raw_line)
            if not rule:
                continue

            if is_exception(rule, exceptions):
                excluded_total += 1
                if rule in target_rules:
                    check__excluded_hits.add(rule)
                continue

            rules_count += 1
            if rule in target_rules:
                check__hits.add(rule)
    except Exception as e:
        error = str(e)

    return {
        "name": name,
        "url": url,
        "rules_count": rules_count,
        "excluded_total": excluded_total,
        "check__hits": sorted(check__hits),
        "check__excluded_hits": sorted(check__excluded_hits),
        "error": error,
    }


def check_local_target_files(target_rules):
    """Быстрая проверка итоговых локальных файлов (ads_list*.txt)."""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    local_results = []

    for rel_path in LOCAL_TARGET_FILES:
        full_path = os.path.join(base_dir, f"../{rel_path}")
        if not os.path.exists(full_path):
            continue
        hits = set()
        try:
            with open(full_path, "r", encoding="utf-8-sig", errors="ignore") as f:
                for raw_line in f:
                    rule = clean_rule(raw_line)
                    if rule and rule in target_rules:
                        hits.add(rule)
        except Exception as e:
            local_results.append((rel_path, [], str(e)))
            continue

        if hits:
            local_results.append((rel_path, sorted(hits), None))

    return local_results


def main():
    report_path = "filters_audit_report.txt"

    if os.path.exists(report_path):
        os.remove(report_path)

    if not os.path.exists("filters_sources.txt"):
        print("❌ Файл filters_sources.txt не найден")
        return

    target_rules = load_target_rules("check_filters.txt")
    if not target_rules:
        print("❌ Список правил для проверки пуст")
        return

    exceptions = load_exceptions("filters_exceptions.dat")
    proxies = get_proxies()
    sources = load_sources("filters_sources.txt")

    print(f"\n🎯 Ищем точных правил: {len(target_rules)}")
    print(f"🔎 Проверяем источников: {len(sources)}\n")

    results = []
    all_found = set()

    for idx, (url, name) in enumerate(sources, 1):
        print(f"[{idx}/{len(sources)}] {name} ({url})")
        res = check_source_check_(url, name, target_rules, exceptions, proxies)
        results.append(res)

        if res["error"]:
            print(f"   ❌ Ошибка: {res['error']}")
        else:
            all_found.update(res["check__hits"])
            hits_cnt = len(res["check__hits"])
            excl_cnt = len(res["check__excluded_hits"])
            print(
                f"   📊 Правил: {res['rules_count']:,} (отсечено: {res['excluded_total']:,}) | Совпадений: {hits_cnt}, в исключениях: {excl_cnt}"
            )
            if res["check__hits"]:
                print(f"   🎯 Найдено: {', '.join(res['check__hits'])}")

    local_results = check_local_target_files(target_rules)
    not_found = sorted(target_rules - all_found)

    report_lines = [
        f"Отчет точных совпадений фильтров от {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Искали правил: {len(target_rules)}",
        "=" * 80,
        "",
    ]

    for r in sorted(results, key=lambda x: len(x["check__hits"]), reverse=True):
        if not (r["check__hits"] or r["check__excluded_hits"] or r["error"]):
            continue
        report_lines.append(f"[{r['name']}] {r['url']}")
        if r["error"]:
            report_lines.append(f"  ❌ Ошибка: {r['error']}")
        else:
            report_lines.append(
                f"  Всего правил: {r['rules_count']:,} | Отсечено исключениями: {r['excluded_total']:,}"
            )
            if r["check__hits"]:
                report_lines.append(
                    f"  🎯 Найдено ({len(r['check__hits'])}): {', '.join(r['check__hits'])}"
                )
            if r["check__excluded_hits"]:
                report_lines.append(
                    f"  🛡️ Отсечено filters_exceptions.dat ({len(r['check__excluded_hits'])}): {', '.join(r['check__excluded_hits'])}"
                )
        report_lines.append("")

    if local_results:
        report_lines.append("-" * 80)
        report_lines.append("Итоговые локальные файлы (ads_list*.txt):")
        for rel_path, hits, err in local_results:
            if err:
                report_lines.append(f"  {rel_path}: ❌ {err}")
            else:
                report_lines.append(
                    f"  {rel_path} ({len(hits)}): {', '.join(hits)}"
                )
        report_lines.append("")

    if not_found:
        report_lines.append(
            f"❓ Не найдены ни в одном источнике ({len(not_found)}): {', '.join(not_found)}"
        )

    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(report_lines))

    print("\n" + "=" * 60)
    print(f"📄 Отчет сохранен в: {os.path.abspath(report_path)}")
    if local_results:
        print("📁 Найдено в итоговых файлах:")
        for rel_path, hits, _ in local_results:
            if hits:
                print(f"   • {rel_path}: {', '.join(hits)}")
    if not_found:
        print(
            f"❓ Не найдено в источниках ({len(not_found)}): {', '.join(not_found)}"
        )


if __name__ == "__main__":
    main()
