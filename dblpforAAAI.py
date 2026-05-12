import csv
import os
import re
import time
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from lxml import html as lxml_html


DBLP_URL = "https://dblp.org/db/conf/aaai/aaai2026.html"

# 指定保存文件夹
OUTPUT_DIR = r"C:\\Users"

OUTPUT_CSV_NAME = "aaai2026_keyword_papers.csv"

YEAR = "2026"
CONF = "AAAI"

# 在这里写关键词
KEYWORDS = [
    "Clustering",
    "Cluster",
]

# any：标题包含任意一个关键词即可
# all：标题必须同时包含所有关键词
MATCH_MODE = "any"

REQUEST_TIMEOUT = 120
MAX_RETRIES = 5

# 请求间隔，避免访问太快
REQUEST_SLEEP_SECONDS = 0.5

# AAAI 官方页面中下载按钮的 XPath
AAAI_DOWNLOAD_XPATH = "/html/body/div/div[1]/div[1]/div/article/div/div[2]/div[2]/ul/li/a"

# DBLP 抓取是否走代理
USE_PROXY_FOR_DBLP = False

# PDF 下载是否走代理
USE_PROXY_FOR_DOWNLOAD = True

# 按你的代理软件实际端口修改
PROXY_URL = "http://127.0.0.1:7897"

PROXIES = {
    "http": PROXY_URL,
    "https": PROXY_URL,
}


def normalize_text(text):
    return re.sub(r"\s+", " ", text or "").strip()


def remove_trailing_title_period(title):
    """
    DBLP 的 span.title 往往会把论文题目最后的英文句号也算进去。
    这里删掉题目末尾多余的句号，避免文件名变成 Title._Author.pdf
    """
    title = normalize_text(title)

    while title.endswith(".") or title.endswith("。"):
        title = title[:-1].rstrip()

    return title


def title_matches(title, keywords, mode="any"):
    if not keywords:
        return True

    title_lower = title.lower()
    keywords_lower = [kw.lower() for kw in keywords]

    if mode == "all":
        return all(kw in title_lower for kw in keywords_lower)

    return any(kw in title_lower for kw in keywords_lower)


def clean_filename_part(text):
    text = normalize_text(text)

    # 删除 Windows 文件名非法字符
    text = re.sub(r'[\\/:*?"<>|]', "", text)

    text = text.replace("\u2013", "-").replace("\u2014", "-")
    text = text.replace("\u00a0", " ")

    # 删除末尾多余的点和空格，避免 Title._Author.pdf
    text = text.rstrip(" .。")

    if len(text) > 180:
        text = text[:180].rstrip(" .。")

    return text


def ensure_pdf_extension(filename):
    """
    防止 pdf.pdf。
    """
    filename = filename.strip()

    while filename.lower().endswith(".pdf"):
        filename = filename[:-4]

    filename = filename.rstrip(" .。")

    return filename + ".pdf"


def build_pdf_name(title, first_author):
    title_part = clean_filename_part(remove_trailing_title_period(title))
    author_part = clean_filename_part(first_author)

    filename = "{}_{}_{}_{}".format(
        YEAR,
        CONF,
        title_part,
        author_part,
    )

    return ensure_pdf_extension(filename)


def create_output_dir():
    os.makedirs(OUTPUT_DIR, exist_ok=True)


def create_session():
    session = requests.Session()

    # 关键：禁止 requests 自动读取系统代理、环境变量代理
    # 否则即使 use_proxy=False，也可能被 VPN / 系统代理影响
    session.trust_env = False

    session.headers.update(
        {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/137.0.0.0 Safari/537.36"
            ),
            "Accept": (
                "text/html,application/xhtml+xml,application/xml;q=0.9,"
                "image/avif,image/webp,image/apng,*/*;q=0.8"
            ),
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Connection": "keep-alive",
        }
    )

    return session


def fetch_text(session, url, allow_redirects=True, use_proxy=False):
    last_error = None

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            request_kwargs = {
                "timeout": REQUEST_TIMEOUT,
                "allow_redirects": allow_redirects,
            }

            if use_proxy:
                request_kwargs["proxies"] = PROXIES

            response = session.get(
                url,
                **request_kwargs,
            )

            response.raise_for_status()
            response.encoding = response.apparent_encoding or "utf-8"

            return response.text, response.url

        except Exception as e:
            last_error = e
            time.sleep(2 * attempt)

    raise RuntimeError("页面请求失败：{}，URL={}".format(last_error, url))


def get_title(entry):
    title_node = entry.select_one("cite span.title")

    if title_node is None:
        return ""

    title = normalize_text(title_node.get_text(" ", strip=True))

    return remove_trailing_title_period(title)


def get_first_author(entry):
    author_node = entry.select_one(
        "cite span[itemprop='author'] span[itemprop='name']"
    )

    if author_node is None:
        author_node = entry.select_one("cite span[itemprop='author']")

    if author_node is None:
        return ""

    return normalize_text(author_node.get_text(" ", strip=True))


def get_official_page_url(entry, base_url):
    """
    抓取 DBLP 左侧 nav.publ 里的按钮链接。

    优先顺序：
    1. ojs.aaai.org
    2. aaai.org
    3. doi.org
    4. nav.publ 里的第一个 a[href]
    """
    links = entry.select("nav.publ a[href]")

    if not links:
        return ""

    scored_links = []

    for index, link in enumerate(links):
        href = link.get("href", "").strip()

        if not href:
            continue

        full_url = urljoin(base_url, href)
        lower = full_url.lower()

        score = 0

        if "ojs.aaai.org" in lower:
            score = 100
        elif "aaai.org" in lower:
            score = 95
        elif "doi.org" in lower:
            score = 80
        elif index == 0:
            score = 50

        scored_links.append((score, index, full_url))

    if not scored_links:
        return ""

    scored_links.sort(key=lambda x: (-x[0], x[1]))

    return scored_links[0][2]


def extract_download_url_by_xpath(page_html, page_url):
    """
    从 AAAI 官方页面中提取下载按钮 href。
    优先使用你提供的完整 XPath。
    """
    if not page_html:
        return ""

    try:
        tree = lxml_html.fromstring(page_html)
        nodes = tree.xpath(AAAI_DOWNLOAD_XPATH)

        if nodes:
            href = nodes[0].get("href", "").strip()

            if href:
                return urljoin(page_url, href)

    except Exception:
        pass

    return ""


def extract_download_url_fallback(page_html, page_url):
    """
    XPath 失效时的兜底规则。
    """
    if not page_html:
        return ""

    soup = BeautifulSoup(page_html, "lxml")

    links = soup.select("a[href]")
    candidates = []

    for index, link in enumerate(links):
        href = link.get("href", "").strip()
        text = normalize_text(link.get_text(" ", strip=True))

        if not href:
            continue

        lower_href = href.lower()
        lower_text = text.lower()

        score = 0

        if "/article/download/" in lower_href:
            score = 100
        elif lower_href.endswith(".pdf"):
            score = 95
        elif "download" in lower_href:
            score = 80
        elif "pdf" in lower_text:
            score = 70
        elif "download" in lower_text:
            score = 60

        if score > 0:
            candidates.append((score, index, urljoin(page_url, href)))

    if not candidates:
        return ""

    candidates.sort(key=lambda x: (-x[0], x[1]))

    return candidates[0][2]


def get_download_url_from_official_page(session, official_url):
    """
    打开 AAAI 官方页面，提取论文 PDF 下载地址。
    """
    if not official_url:
        return "", ""

    try:
        page_html, final_page_url = fetch_text(
            session,
            official_url,
            allow_redirects=True,
            use_proxy=USE_PROXY_FOR_DOWNLOAD,
        )

        download_url = extract_download_url_by_xpath(
            page_html,
            final_page_url,
        )

        if not download_url:
            download_url = extract_download_url_fallback(
                page_html,
                final_page_url,
            )

        return final_page_url, download_url

    except Exception:
        return official_url, ""


def download_pdf(session, download_url, save_path, referer_url=""):
    """
    下载 PDF 到指定路径。
    文件名直接使用 CSV 第一列 filename。
    """
    if not download_url:
        return False, "没有下载地址"

    headers = {
        "User-Agent": session.headers.get("User-Agent", ""),
        "Accept": "application/pdf,application/octet-stream,*/*",
    }

    if referer_url:
        headers["Referer"] = referer_url

    temp_path = save_path + ".download"

    last_error = None

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            with session.get(
                download_url,
                headers=headers,
                timeout=REQUEST_TIMEOUT,
                allow_redirects=True,
                stream=True,
                proxies=PROXIES if USE_PROXY_FOR_DOWNLOAD else None,
            ) as response:

                content_type = response.headers.get("Content-Type", "").lower()

                with open(temp_path, "wb") as f:
                    for chunk in response.iter_content(chunk_size=1024 * 128):
                        if chunk:
                            f.write(chunk)

            if os.path.getsize(temp_path) == 0:
                raise RuntimeError("下载文件大小为 0")

            # 简单检查 PDF 头。部分服务器 content-type 不准，所以不只看 content-type。
            with open(temp_path, "rb") as f:
                header = f.read(5)

            if header != b"%PDF-":
                # 有些服务器返回 HTML 错误页，这里避免保存成假 PDF
                os.remove(temp_path)
                raise RuntimeError("下载内容不是 PDF，Content-Type={}".format(content_type))

            if os.path.exists(save_path):
                os.remove(save_path)

            os.rename(temp_path, save_path)

            return True, "下载成功"

        except Exception as e:
            last_error = e

            if os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except Exception:
                    pass

            time.sleep(2 * attempt)

    return False, "下载失败：{}".format(last_error)


def parse_dblp_entries(dblp_html):
    soup = BeautifulSoup(dblp_html, "lxml")

    entries = soup.select("li.entry")
    papers = []

    for entry in entries:
        title = get_title(entry)

        if not title:
            continue

        if not title_matches(title, KEYWORDS, MATCH_MODE):
            continue

        first_author = get_first_author(entry)

        if not first_author:
            continue

        official_url = get_official_page_url(entry, DBLP_URL)
        filename = build_pdf_name(title, first_author)

        papers.append(
            {
                "title": title,
                "first_author": first_author,
                "filename": filename,
                "official_url": official_url,
            }
        )

    return papers


def write_csv(rows, output_csv_path):
    with open(output_csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)

        writer.writerow(
            [
                "filename",
                "official_page_url",
                "download_url",
                "download_status",
            ]
        )

        for row in rows:
            writer.writerow(
                [
                    row["filename"],
                    row["official_url"],
                    row["download_url"],
                    row["download_status"],
                ]
            )


def main():
    create_output_dir()

    output_csv_path = os.path.join(OUTPUT_DIR, OUTPUT_CSV_NAME)

    session = create_session()

    dblp_html, final_dblp_url = fetch_text(
        session,
        DBLP_URL,
        allow_redirects=True,
        use_proxy=USE_PROXY_FOR_DBLP,
    )

    papers = parse_dblp_entries(dblp_html)

    total = len(papers)
    rows = []

    print("共找到符合关键词的论文：{} 篇".format(total))
    print("PDF 和 CSV 将保存到：{}".format(OUTPUT_DIR))

    for index, paper in enumerate(papers, start=1):
        title = paper["title"]
        filename = paper["filename"]

        print("\n[{}/{}] 正在处理：{}".format(index, total, title))
        print("文件名：{}".format(filename))

        official_url = paper["official_url"]

        final_official_url, download_url = get_download_url_from_official_page(
            session,
            official_url,
        )

        save_path = os.path.join(OUTPUT_DIR, filename)

        success, status = download_pdf(
            session=session,
            download_url=download_url,
            save_path=save_path,
            referer_url=final_official_url,
        )

        if success:
            print("下载成功")
        else:
            print(status)

        rows.append(
            {
                "filename": filename,
                "official_url": final_official_url,
                "download_url": download_url,
                "download_status": status,
            }
        )

        # 每处理一篇就写一次 CSV，防止中途断掉导致结果丢失
        write_csv(rows, output_csv_path)

        time.sleep(REQUEST_SLEEP_SECONDS)

    print("\n处理完成")
    print("CSV 已保存：{}".format(output_csv_path))


if __name__ == "__main__":
    main()