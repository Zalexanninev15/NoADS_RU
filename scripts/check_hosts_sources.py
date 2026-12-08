import os
import re
from datetime import datetime

import requests

# Список точных хостов (используется, если нет файла check_domains.txt)
DEFAULT_TARGET_HOSTS = {
    "kp.ru",
    "rutube.ru",
    "1tv.ru",
    "typeform.com",
    "form.typeform.com",
    "tinyurl.com",
    "www.tinyurl.com",
    "account.afterpay.com",
}

DOMAIN_PATTERN = re.compile(
    r"^(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)*[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$"
)
IP_PATTERN = re.compile(r"^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}$")


def load_target_hosts(target_file="check_domains.txt"):
    if not os.path.exists(target_file):
        return set(h.lower().strip() for h in DEFAULT_TARGET_HOSTS if h.strip())

    targets = set()
    with open(target_file, "r", encoding="utf-8-sig") as f:
        for raw in f:
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            parts = line.split()
            if len(parts) >= 2 and IP_PATTERN.match(parts[0]):
                for d in parts[1:]:
                    targets.add(d.lower())
            else:
                targets.add(parts[0].lower())
    return targets


def load_exceptions(exc_file="hosts_exceptions.dat"):
    exceptions = {"check_": set(), "regex": []}
    if not os.path.exists(exc_file):
        return exceptions
    try:
        with open(exc_file, "r", encoding="utf-8-sig") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#"):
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


def is_exception(host, exceptions):
    if not host or not exceptions:
        return False
    if host in exceptions.get("check_", ()):
        return True
    for pat in exceptions.get("regex", ()):
        if pat.search(host):
            return True
    return False


def is_valid_domain(domain):
    if not domain or len(domain) > 253:
        return False
    if domain in ("0.0.0.0", "localhost", "255.255.255.255"):
        return False
    return bool(DOMAIN_PATTERN.match(domain))


def parse_hosts_line(line):
    line = line.strip()
    if not line or line.startswith("#"):
        return None, []
    if "#" in line:
        line = line.split("#", 1)[0].strip()
    parts = line.split()
    if len(parts) < 2:
        return None, []
    ip = parts[0]
    if not IP_PATTERN.match(ip):
        return None, []
    domains = []
    for domain in parts[1:]:
        domain = domain.strip().lower()
        if domain and is_valid_domain(domain):
            domains.append(domain)
    return ip, domains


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


def load_sources(filename="hosts_sources.txt"):
    sources = []
    with open(filename, "r", encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            prefix_match = re.match(r"^\[(\w+)\]\s*(.+)$", line)
            if prefix_match:
                tag = prefix_match.group(1)
                source = prefix_match.group(2).strip()
            else:
                tag = "STD"
                source = line
            sources.append((tag, source))
    return sources


def iter_source_lines(source_path, proxies):
    is_domain_only = source_path.endswith("D")
    clean_path = source_path[:-1].strip() if is_domain_only else source_path

    if clean_path.startswith(("http://", "https://")):
        headers = {
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36"
        }
        with requests.get(
            clean_path, headers=headers, proxies=proxies, timeout=60, stream=True
        ) as resp:
            resp.raise_for_status()
            for raw_line in resp.iter_lines():
                if raw_line is not None:
                    yield raw_line.decode("utf-8", errors="ignore"), is_domain_only
    else:
        if not os.path.exists(clean_path):
            raise FileNotFoundError(f"Файл не найден: {clean_path}")
        with open(clean_path, "r", encoding="utf-8-sig", errors="ignore") as f:
            for line in f:
                yield line, is_domain_only


def check_source_check_(tag, source_path, target_hosts, exceptions, proxies):
    blocker_count = 0
    bypass_count = 0
    check__blocker_hits = set()
    check__bypass_hits = set()
    check__excluded_hits = set()
    error = None

    try:
        for line, is_domain_only in iter_source_lines(source_path, proxies):
            if is_domain_only:
                domain = line.split("#")[0].strip().lower()
                if not domain or not is_valid_domain(domain):
                    continue
                if is_exception(domain, exceptions):
                    if domain in target_hosts:
                        check__excluded_hits.add(domain)
                    continue
                blocker_count += 1
                if domain in target_hosts:
                    check__blocker_hits.add(domain)
            else:
                ip, domains = parse_hosts_line(line)
                if ip is None:
                    continue
                is_blocker = ip in ("0.0.0.0", "127.0.0.1", "0.0.0.1")
                for domain in domains:
                    if is_exception(domain, exceptions):
                        if domain in target_hosts:
                            check__excluded_hits.add(domain)
                        continue
                    if is_blocker:
                        blocker_count += 1
                        if domain in target_hosts:
                            check__blocker_hits.add(domain)
                    else:
                        bypass_count += 1
                        if domain in target_hosts:
                            check__bypass_hits.add(domain)
    except Exception as e:
        error = str(e)

    return {
        "tag": tag,
        "source": source_path,
        "blocker_count": blocker_count,
        "bypass_count": bypass_count,
        "check__blocker_hits": sorted(check__blocker_hits),
        "check__bypass_hits": sorted(check__bypass_hits),
        "check__excluded_hits": sorted(check__excluded_hits),
        "error": error,
    }


def main():
    report_path = "hosts_audit_report.txt"

    if os.path.exists(report_path):
        os.remove(report_path)

    if not os.path.exists("hosts_sources.txt"):
        print("❌ Файл hosts_sources.txt не найден")
        return

    target_hosts = load_target_hosts("check_domains.txt")
    if not target_hosts:
        print("❌ Список доменов для проверки пуст")
        return

    exceptions = load_exceptions("hosts_exceptions.dat")
    proxies = get_proxies()
    sources = load_sources("hosts_sources.txt")

    print(f"\n🎯 Ищем точных доменов: {len(target_hosts)}")
    print(f"🔎 Проверяем источников: {len(sources)}\n")

    results = []
    all_found_blocker = set()

    for idx, (tag, source_path) in enumerate(sources, 1):
        print(f"[{idx}/{len(sources)}] [{tag}] {source_path}")
        res = check_source_check_(tag, source_path, target_hosts, exceptions, proxies)
        results.append(res)

        if res["error"]:
            print(f"   ❌ Ошибка: {res['error']}")
        else:
            all_found_blocker.update(res["check__blocker_hits"])
            hits_cnt = len(res["check__blocker_hits"])
            bypass_cnt = len(res["check__bypass_hits"])
            excl_cnt = len(res["check__excluded_hits"])
            print(
                f"   📊 Блокировок: {res['blocker_count']:,} | Точных совпадений: блок={hits_cnt}, обход={bypass_cnt}, в исключениях={excl_cnt}"
            )
            if res["check__blocker_hits"]:
                print(f"   🎯 Найдено в блокировках: {', '.join(res['check__blocker_hits'])}")

    not_found = sorted(target_hosts - all_found_blocker)

    report_lines = [
        f"Отчет точных совпадений от {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Искали доменов: {len(target_hosts)}",
        "=" * 80,
        "",
    ]
    for r in sorted(results, key=lambda x: len(x["check__blocker_hits"]), reverse=True):
        if not (r["check__blocker_hits"] or r["check__bypass_hits"] or r["check__excluded_hits"] or r["error"]):
            continue
        report_lines.append(f"[{r['tag']}] {r['source']}")
        if r["error"]:
            report_lines.append(f"  ❌ Ошибка: {r['error']}")
        else:
            report_lines.append(
                f"  Всего в источнике: {r['blocker_count']:,} блок / {r['bypass_count']:,} обход"
            )
            if r["check__blocker_hits"]:
                report_lines.append(f"  🎯 В блокировках ({len(r['check__blocker_hits'])}): {', '.join(r['check__blocker_hits'])}")
            if r["check__bypass_hits"]:
                report_lines.append(f"  🦙 В обходах ({len(r['check__bypass_hits'])}): {', '.join(r['check__bypass_hits'])}")
            if r["check__excluded_hits"]:
                report_lines.append(f"  🛡️ Отсечено hosts_exceptions.dat ({len(r['check__excluded_hits'])}): {', '.join(r['check__excluded_hits'])}")
        report_lines.append("")

    if not_found:
        report_lines.append(f"❓ Не найдены ни в одном источнике ({len(not_found)}): {', '.join(not_found)}")

    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(report_lines))

    print("\n" + "=" * 60)
    print(f"📄 Отчет сохранен в: {os.path.abspath(report_path)}")
    if not_found:
        print(f"❓ Не найдено ни в одном источнике ({len(not_found)}): {', '.join(not_found)}")


if __name__ == "__main__":
    main()
