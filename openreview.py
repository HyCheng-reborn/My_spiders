import os
import re
import time
import requests
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.chrome.options import Options
from openpyxl import Workbook

# --- 您需要配置的部分 ---
SEARCH_KEYWORD = "federated"
# 【重要】请将这里替换为您想保存PDF的本地文件夹路径
DOWNLOAD_DIRECTORY = "C:\\"
# --- 配置结束 ---

TARGET_URL = "https://openreview.net/group?id=ICLR.cc/2026/Conference#tab-accept-poster"


def sanitize_filename(filename):
    """移除文件名中的非法字符，包括换行符"""
    cleaned_filename = filename.replace('\n', ' ').replace('\r', ' ')
    return re.sub(r'[\\/*?:"<>|]', "", cleaned_filename).strip()


def download_pdf(url, filepath):
    if url.startswith('/'):
        full_url = "https://openreview.net" + url
    else:
        full_url = url
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'}
        response = requests.get(full_url, headers=headers, stream=True, timeout=60)
        response.raise_for_status()
        with open(filepath, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
        print(f"  ✅ 成功下载到: {filepath}")
        return True
    except requests.exceptions.RequestException as e:
        print(f"  ❌ 下载失败: {full_url}, 错误: {e}")
        return False


def main():
    if DOWNLOAD_DIRECTORY == "YOUR_DOWNLOAD_PATH_HERE":
        print("错误：请在脚本中设置 `DOWNLOAD_DIRECTORY` 变量。")
        return
    if not os.path.exists(DOWNLOAD_DIRECTORY):
        os.makedirs(DOWNLOAD_DIRECTORY)

    # --- 新增：初始化Excel工作簿 ---
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Downloaded Papers Log"
    sheet.append(["Paper Title", "First Author"])  # 写入表头
    # --- 新增结束 ---

    options = Options()
    options.add_argument(
        'user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36')
    options.add_experimental_option('excludeSwitches', ['enable-automation'])
    options.add_experimental_option('useAutomationExtension', False)

    print("正在启动Chrome浏览器...")
    service = ChromeService(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=options)

    try:
        print(f"正在访问: {TARGET_URL}")
        driver.get(TARGET_URL)
        print("强制等待60秒，确保页面完全渲染...")
        time.sleep(60)
        print("-> 等待完成。")
        wait = WebDriverWait(driver, 20)

        print("正在定位唯一的、可见的搜索框...")
        search_box_selector = (By.CSS_SELECTOR, "#accept-poster form.notes-search-form input.form-control")
        search_box = wait.until(EC.element_to_be_clickable(search_box_selector))
        print("-> 成功！搜索框已定位并可交互！")

        original_first_paper = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "#accept-poster div.note")))
        print(f"正在输入关键词: '{SEARCH_KEYWORD}'")
        search_box.clear()
        search_box.send_keys(SEARCH_KEYWORD)
        print("等待搜索结果刷新...")
        wait.until(EC.staleness_of(original_first_paper))
        print("搜索结果已刷新！")

        page_count = 1
        while True:
            print("-" * 50)
            print(f"正在处理第 {page_count} 页...")

            time.sleep(2)  # 翻页后短暂等待，让所有元素加载
            paper_elements = driver.find_elements(By.CSS_SELECTOR, "#accept-poster div.note")

            print(f"在本页找到 {len(paper_elements)} 篇论文，开始下载...")
            for paper in paper_elements:
                try:
                    title_element = paper.find_element(By.CSS_SELECTOR, "h4 > a")
                    title = title_element.text.strip()
                    if not title: continue
                    print(f"\n📄 正在处理论文: {title.replace(chr(10), ' ')}")
                    first_author = ""
                    try:
                        author_element = paper.find_element(By.CSS_SELECTOR, ".note-authors a")
                        first_author = author_element.text.strip()
                        print(f"  -> 第一作者: {first_author}")
                    except NoSuchElementException:
                        print("  -> 未能找到作者信息。")

                    # --- 新增：将标题和作者写入Excel ---
                    sheet.append([title, first_author])
                    # --- 新增结束 ---

                    pdf_link_element = paper.find_element(By.CLASS_NAME, "pdf-link")
                    pdf_url = pdf_link_element.get_attribute('href')
                    sanitized_title = sanitize_filename(title)
                    sanitized_author = sanitize_filename(first_author)
                    if sanitized_author:
                        filename = f"2025_NIPS_{sanitized_title}_{sanitized_author}.pdf"
                    else:
                        filename = f"2025_NIPS_{sanitized_title}.pdf"
                    filepath = os.path.join(DOWNLOAD_DIRECTORY, filename)
                    if os.path.exists(filepath):
                        print(f"  🟡 文件已存在，跳过: {filename}")
                        continue
                    download_pdf(pdf_url, filepath)
                except Exception as e:
                    print(f"  ❌ 处理某个条目时出错: {e}")

            # --- 核心修改：使用原生Click进行翻页 ---
            try:
                # 定位“下一页”按钮的<a>标签
                # next_page_button_xpath = "//*[@id=\"accept-poster\"]/div/div/nav/ul/li[4]/a"
                # "//*[@id=\"accept-poster\"]/div/div/nav/ul/li[5]/a"
                next_page_button_xpath = "//*[@id=\"accept-poster\"]/div/div/nav/ul/li["+str(page_count+3)+"]/a"

                # 检查按钮是否存在并且是可点击的
                wait.until(EC.element_to_be_clickable((By.XPATH, next_page_button_xpath)))
                next_page_button = driver.find_element(By.XPATH, next_page_button_xpath)

                # 获取翻页前的第一个论文元素作为标记
                first_paper_before_click = driver.find_element(By.CSS_SELECTOR, "#accept-poster div.note")

                # 滚动到按钮位置
                driver.execute_script("arguments[0].scrollIntoView({behavior: 'smooth', block: 'center'});",
                                      next_page_button)
                time.sleep(1)

                # 使用Selenium原生的click方法
                next_page_button.click()

                print("\n已点击“下一页”，等待页面刷新...")

                # 智能等待页面刷新
                wait.until(EC.staleness_of(first_paper_before_click))

                print("-> 页面已刷新，额外等待5秒确保内容完全渲染...")
                time.sleep(5)

                page_count += 1

            except (NoSuchElementException, TimeoutException):
                # 如果找不到按钮，或者等待按钮可点击时超时（说明它被disabled了），则结束循环
                print("\n未找到可点击的“下一页”按钮，所有页面处理完毕。")
                break
            # --- 修改结束 ---

    except Exception as e:
        print("\n" + "=" * 50)
        print(f"在执行过程中发生意外错误: {type(e).__name__}")
        print(f"详细错误信息: {e}")
        print("=" * 50 + "\n")

    finally:

        # --- 新增：保存Excel文件 ---
        excel_filepath = os.path.join(DOWNLOAD_DIRECTORY, "paper_log(poster).xlsx")
        try:
            workbook.save(excel_filepath)
            print("-" * 50)
            print(f"📝 Excel日志已保存到: {excel_filepath}")
        except Exception as e:
            print(f"❌ 保存Excel日志时出错: {e}")
        # --- 新增结束 ---

        print("\n所有任务完成或遇到错误，关闭浏览器。")
        driver.quit()


if __name__ == "__main__":
    main()
