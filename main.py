# 高速搶單版本 (極速調校 + 同頁補點 + 已搶過濾推播 + 雙哨兵無縫交接)
import os
import time
import re
import requests
from datetime import datetime, timezone, timedelta
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager
from selenium.common.exceptions import TimeoutException

TAIPEI_TZ = timezone(timedelta(hours=8))

# ==================== 🎯 搶單目標設定 ====================
TARGET_KEYWORDS = [""]
ALLOWED_DATES = ["1-11", "1-12", "1-13", "1-14", "1-15"]
# ========================================================

def send_discord_push(text):
    webhook_url = os.getenv("DISCORD_WEBHOOK_URL")
    if not webhook_url:
        return
    try:
        requests.post(webhook_url, json={"content": text}, timeout=5)
    except Exception:
        pass

def safe_click(driver, element):
    try:
        driver.execute_script("""
            var elem = arguments[0];
            if (elem.click) {
                elem.click();
            } else if (elem.parentElement && elem.parentElement.click) {
                elem.parentElement.click();
            } else {
                var evt = new MouseEvent('click', { bubbles: true, cancelable: true, view: window });
                elem.dispatchEvent(evt);
            }
        """, element)
        return True
    except Exception:
        try:
            element.click()
            return True
        except Exception:
            return False

def login_eip(driver, username, password):
    login_url = "https://eip2.sag.tw/SAGWeb/pages/authentication/login-v1"
    
    # 重登前先徹底清除過期的舊 Cookie，防止 Session 衝突卡死
    try:
        driver.delete_all_cookies()
    except Exception:
        pass

    driver.get(login_url)
    
    wait = WebDriverWait(driver, 20)
    user_inputs = wait.until(EC.presence_of_all_elements_located((By.CSS_SELECTOR, "input[type='text'], input[name*='user'], input[id*='user']")))
    user_inputs[0].clear()
    user_inputs[0].send_keys(username)

    pass_inputs = driver.find_elements(By.CSS_SELECTOR, "input[type='password']")
    pass_inputs[0].clear()
    pass_inputs[0].send_keys(password)

    buttons = driver.find_elements(By.CSS_SELECTOR, "button[type='submit'], button, input[type='submit']")
    for btn in buttons:
        if any(w in btn.text for w in ["登入", "Login"]) or btn.get_attribute("type") == "submit":
            safe_click(driver, btn)
            break
            
    # 動態等待網址跳離 login 頁面（最長等 10 秒），確保伺服器已核發新憑證才放行
    for _ in range(20):
        time.sleep(0.5)
        if "login" not in driver.current_url.lower():
            break
    time.sleep(1.0)

def check_and_auto_order(driver, targets, allowed_dates, secured_dates):
    try:
        noodle_tabs = WebDriverWait(driver, 2).until(
            EC.presence_of_all_elements_located((By.XPATH, "//*[text()='麵食' or contains(text(), '麵食')]"))
        )
        for tab in noodle_tabs:
            if tab.is_displayed():
                safe_click(driver, tab)
                break
    except Exception:
        pass
    
    # 維持高速版 1.0 秒黃金節奏
    time.sleep(1.0) 
    
    body_text = driver.find_element(By.TAG_NAME, "body").text
    lines = [line.strip() for line in body_text.split("\n") if line.strip()]

    current_date = ""
    parsed_items = []
    available_meals = []
    success_orders = []

    for line in lines:
        cleaned = line.replace("∞", "").strip()
        date_match = re.search(r'(\d{2}-\d{2})\s*[一二三四五]', cleaned)
        if date_match:
            current_date = date_match.group(1)
            continue
        match = re.search(r'(\d+)\s*$', cleaned)
        if match:
            quota = int(match.group(1))
            meal_name = cleaned[:match.start()].strip()
            if meal_name:
                parsed_items.append((current_date, meal_name, quota))

    # ==================== ⚡ 執行搶單迴圈 ====================
    for date_str, meal_name, quota in parsed_items:
        if quota <= 0:
            continue
        if allowed_dates and not any(allowed in date_str for allowed in allowed_dates):
            continue
        if not any(t in meal_name for t in targets):
            continue

        target_date_key = date_str if date_str else meal_name
        if target_date_key in secured_dates:
            continue

        print(f"\n[搶單觸發] 🎯 極速鎖定：{target_date_key} {meal_name} (名額: {quota})")

        # 🌟 同頁補點機制：最多嘗試 2 次，避免第一擊因前端剛載入失手就直接重整網頁
        for click_try in range(2):
            clicked_bowl = False

            # 🛡️ 視覺防禦判定（檢測黃色底色）
            try:
                date_rows = driver.find_elements(By.XPATH, f"//*[contains(text(), '{date_str}')]")
                for d_elem in date_rows:
                    row_container = d_elem.find_element(
                        By.XPATH, 
                        "./ancestor::div[contains(@class, 'card-header') or contains(@class, 'header') or contains(@style, 'pink') or count(.//button | .//svg | .//img) >= 3][1]"
                    )
                    
                    is_yellow = driver.execute_script(r"""
                        function isY(node) {
                            if (!node) return false;
                            var rgba = window.getComputedStyle(node).backgroundColor;
                            var m = rgba.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/);
                            if (m) {
                                var r = parseInt(m[1]), g = parseInt(m[2]), b = parseInt(m[3]);
                                return (r > 190 && g > 190 && (r - b > 15));
                            }
                            return false;
                        }
                        var elem = arguments[0];
                        return isY(elem) || isY(elem.parentElement) || (elem.firstElementChild ? isY(elem.firstElementChild) : false);
                    """, row_container)

                    if is_yellow:
                        print(f"⏩ [視覺判定] {date_str} 呈現黃色底（已有訂單），自動略過！")
                        secured_dates.add(target_date_key)
                        clicked_bowl = "SKIP"
                        break

                    clickables = row_container.find_elements(By.XPATH, ".//button | .//*[name()='svg'] | .//img | .//i | .//span[contains(@class, 'btn')]")
                    if len(clickables) >= 3:
                        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", clickables[2])
                        if safe_click(driver, clickables[2]):
                            clicked_bowl = True
                            print(f"[步驟 1] 👉 成功點擊 {date_str} 麵碗 (第 {click_try+1} 次嘗試)，等待彈窗...")
                            break
            except Exception:
                pass

            if clicked_bowl == "SKIP":
                break

            if not clicked_bowl and date_str:
                try:
                    noodle_icon = driver.find_element(By.XPATH, f"(//*[contains(text(), '{date_str}')]/following::*[(self::button or self::img or name()='svg') and not(contains(@class, 'arrow'))])[3]")
                    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", noodle_icon)
                    if safe_click(driver, noodle_icon):
                        clicked_bowl = True
                        print(f"[步驟 1] 👉 成功點擊 {date_str} 麵碗 (第 {click_try+1} 次嘗試)，等待彈窗...")
                except Exception:
                    pass

            if not clicked_bowl:
                break

            # ⚡ 動態攔截彈窗與防退訂機制（極速縮短至 1.5 秒超時）
            try:
                wait = WebDriverWait(driver, 1.5)
                wait.until(EC.presence_of_all_elements_located((By.XPATH, "//button[contains(text(), 'Accept') or contains(text(), '確定') or contains(text(), 'Cancel')]")))
                
                time.sleep(0.2) 
                modal_text = driver.find_element(By.TAG_NAME, "body").text
                
                if "是否取消" in modal_text or "確定要取消" in modal_text:
                    print(f"🛑 [防禦攔截] 發現 {date_str} 已有訂單 (跳出取消視窗)！立即中斷操作並關閉視窗。")
                    cancel_btns = driver.find_elements(By.XPATH, "//button[contains(text(), 'Cancel') or contains(text(), '取消')]")
                    for cbtn in cancel_btns:
                        if cbtn.is_displayed():
                            safe_click(driver, cbtn)
                            break
                    secured_dates.add(target_date_key)
                    break
                
                accept_btns = driver.find_elements(By.XPATH, "//button[contains(text(), 'Accept') or contains(text(), '確定')]")
                for abtn in accept_btns:
                    if abtn.is_displayed():
                        safe_click(driver, abtn)
                        print(f"[步驟 2] 👉 成功點擊彈窗【Accept】按鈕")
                        break

                for _ in range(15):
                    page_after = driver.find_element(By.TAG_NAME, "body").text
                    if "數量不足" in page_after:
                        print(f"❌ 搶單失敗：{date_str} 名額被極限秒殺。")
                        break
                    elif "吃麵" in page_after:
                        print(f"🎉 搶單成功：{date_str} {meal_name}")
                        secured_dates.add(target_date_key)
                        success_orders.append(f"{date_str} {meal_name}")
                        break
                    time.sleep(0.1)
                break  # 彈窗已處理完畢，跳出重試迴圈

            except TimeoutException:
                if click_try == 0:
                    print(f"[重試補點] ⚠️ {date_str} 彈窗未跳出，0.3 秒後於同頁進行第 2 次點擊...")
                    time.sleep(0.3)
                else:
                    print("[下單異常]: TimeoutException - 連續 2 次點擊彈跳視窗均未跳出。")
            except Exception as e:
                error_type = type(e).__name__
                print(f"[下單異常]: {error_type} - {e}")
                break

    # ==================== 🔔 過濾推播清單 ====================
    # 只有在搶單結束後「仍未搶到」且「屬於目標日期」的項目，才加入剩餘份數通知
    for date_str, meal_name, quota in parsed_items:
        if quota <= 0:
            continue
        if allowed_dates and not any(allowed in date_str for allowed in allowed_dates):
            continue
        target_date_key = date_str if date_str else meal_name
        if target_date_key in secured_dates:
            continue
        available_meals.append((f"{date_str} {meal_name}", quota))

    return available_meals, success_orders

def main():
    username = os.getenv("EIP_USER")
    password = os.getenv("EIP_PASS")

    if not username or not password:
        return

    chrome_options = Options()
    chrome_options.add_argument("--headless=new")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--window-size=1280,800")
    prefs = {"profile.managed_default_content_settings.images": 2, "profile.default_content_setting_values.notifications": 2}
    chrome_options.add_experimental_option("prefs", prefs)
    chrome_options.page_load_strategy = 'eager' 

    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=chrome_options)
    driver.set_page_load_timeout(30)

    try:
        login_success = False
        for attempt in range(3):
            try:
                login_eip(driver, username, password)
                login_success = True
                break
            except Exception as e:
                error_name = type(e).__name__
                print(f"⚠️ 初次登入延遲/失敗 (嘗試 {attempt+1}/3): {error_name}... 3 秒後重試")
                time.sleep(3)

        if not login_success:
            print("❌ EIP 系統登入失敗次數過多，終止本次腳本。")
            return

        meal_url = "https://eip2.sag.tw/SAGWeb/SAG/BookMeal"
        print("⚡ 極速調校版啟動中 (同頁補點 + 已搶過濾推播 + 5.5 小時安全交接)...")

        max_checks = 99999
        max_duration_seconds = int(5.5 * 3600)  # 跑滿 5.5 小時主動安全下班
        start_time = time.time()
        
        check_interval = 0.5  # 🌟 極速巡檢間隔：從 1.5 秒壓縮至 0.5 秒
        last_notified_items = set()
        secured_dates = set()

        for i in range(1, max_checks + 1):
            now_str = datetime.now(TAIPEI_TZ).strftime("%H:%M:%S")
            
            if time.time() - start_time >= max_duration_seconds:
                print(f"[{now_str}] ✅ 已連續執行滿 5.5 小時（共巡檢 {i-1} 次），安全交棒給下一班排程！")
                break
            
            try:
                driver.get(meal_url)

                if "login" in driver.current_url.lower():
                    print(f"[{now_str}] 偵測到登入狀態失效，嘗試重新登入...")
                    login_eip(driver, username, password)
                    driver.get(meal_url)

                available_meals, success_orders = check_and_auto_order(driver, TARGET_KEYWORDS, ALLOWED_DATES, secured_dates)

                if success_orders:
                    success_text = f"🎉 **【⚡ 極速搶單成功！】**\n時間：`{now_str}`\n已為您搶下：\n" + "\n".join([f"> 🍜 **{m}**" for m in success_orders])
                    send_discord_push(success_text)

                available_desc = [f"🍜 {m} (剩餘: {q})" for m, q in available_meals]
                current_set = set(available_desc)

                if available_desc and current_set != last_notified_items:
                    alert_text = f"🔥 **【名額釋出】**\n時間：`{now_str}`\n釋出項目：\n" + "\n".join([f"> {item}" for item in available_desc])
                    send_discord_push(alert_text)
                    last_notified_items = current_set
                elif not available_desc:
                    if i % 20 == 0:
                        print(f"[{now_str}] 巡檢正常運作中... 第 {i} 次")

                time.sleep(check_interval)

            except Exception as loop_e:
                error_name = type(loop_e).__name__
                print(f"[{now_str}] ⚠️ 第 {i} 次巡檢發生單次異常 ({error_name})，將於 3 秒後自動重試...")
                time.sleep(3) 

    except Exception as e:
        print(f"❌ 嚴重異常，程式中止: {e}")
        send_discord_push(f"⚠️ **訂餐搶單腳本嚴重異常**: `{e}`")
    finally:
        driver.quit()

if __name__ == "__main__":
    main()

# #高速搶單版本 實測結果搶完偵測還有30碗 經3周測試100%成功率
# import os
# import time
# import re
# import requests
# from datetime import datetime, timezone, timedelta
# from selenium import webdriver
# from selenium.webdriver.chrome.service import Service
# from selenium.webdriver.chrome.options import Options
# from selenium.webdriver.common.by import By
# from selenium.webdriver.support.ui import WebDriverWait
# from selenium.webdriver.support import expected_conditions as EC
# from webdriver_manager.chrome import ChromeDriverManager
# from selenium.common.exceptions import TimeoutException

# TAIPEI_TZ = timezone(timedelta(hours=8))

# # ==================== 🎯 搶單目標設定 ====================
# TARGET_KEYWORDS = [""]
# ALLOWED_DATES = ["11-16", "11-17", "11-18", "11-19", "11-20"]
# # ========================================================

# def send_discord_push(text):
#     webhook_url = os.getenv("DISCORD_WEBHOOK_URL")
#     if not webhook_url:
#         return
#     try:
#         requests.post(webhook_url, json={"content": text}, timeout=5)
#     except Exception:
#         pass

# def safe_click(driver, element):
#     try:
#         driver.execute_script("""
#             var elem = arguments[0];
#             if (elem.click) {
#                 elem.click();
#             } else if (elem.parentElement && elem.parentElement.click) {
#                 elem.parentElement.click();
#             } else {
#                 var evt = new MouseEvent('click', { bubbles: true, cancelable: true, view: window });
#                 elem.dispatchEvent(evt);
#             }
#         """, element)
#         return True
#     except Exception:
#         try:
#             element.click()
#             return True
#         except Exception:
#             return False

# def login_eip(driver, username, password):
#     login_url = "https://eip2.sag.tw/SAGWeb/pages/authentication/login-v1"
#     driver.get(login_url)
    
#     # 🛡️ 初次登入放寬至 20 秒等待，避免 GitHub 偶發網路延遲
#     wait = WebDriverWait(driver, 20)
#     user_inputs = wait.until(EC.presence_of_all_elements_located((By.CSS_SELECTOR, "input[type='text'], input[name*='user'], input[id*='user']")))
#     user_inputs[0].clear()
#     user_inputs[0].send_keys(username)

#     pass_inputs = driver.find_elements(By.CSS_SELECTOR, "input[type='password']")
#     pass_inputs[0].clear()
#     pass_inputs[0].send_keys(password)

#     buttons = driver.find_elements(By.CSS_SELECTOR, "button[type='submit'], button, input[type='submit']")
#     for btn in buttons:
#         if any(w in btn.text for w in ["登入", "Login"]) or btn.get_attribute("type") == "submit":
#             safe_click(driver, btn)
#             break
#     time.sleep(2)

# def check_and_auto_order(driver, targets, allowed_dates, secured_dates):
#     try:
#         noodle_tabs = WebDriverWait(driver, 2).until(
#             EC.presence_of_all_elements_located((By.XPATH, "//*[text()='麵食' or contains(text(), '麵食')]"))
#         )
#         for tab in noodle_tabs:
#             if tab.is_displayed():
#                 safe_click(driver, tab)
#                 break
#     except Exception:
#         pass
    
#     # 🌟 關鍵修正：給予網頁 1.0 秒時間切換至麵食分頁並渲染 DOM，避免讀不到資料
#     time.sleep(1.0) 
    
#     body_text = driver.find_element(By.TAG_NAME, "body").text
#     lines = [line.strip() for line in body_text.split("\n") if line.strip()]

#     current_date = ""
#     parsed_items = []
#     available_meals = []
#     success_orders = []

#     for line in lines:
#         cleaned = line.replace("∞", "").strip()
#         date_match = re.search(r'(\d{2}-\d{2})\s*[一二三四五]', cleaned)
#         if date_match:
#             current_date = date_match.group(1)
#             continue
#         match = re.search(r'(\d+)\s*$', cleaned)
#         if match:
#             quota = int(match.group(1))
#             meal_name = cleaned[:match.start()].strip()
#             if meal_name:
#                 parsed_items.append((current_date, meal_name, quota))
#                 if quota > 0:
#                     available_meals.append((f"{current_date} {meal_name}", quota))

#     for date_str, meal_name, quota in parsed_items:
#         if quota <= 0:
#             continue
#         if allowed_dates and not any(allowed in date_str for allowed in allowed_dates):
#             continue
#         if not any(t in meal_name for t in targets):
#             continue

#         target_date_key = date_str if date_str else meal_name
#         if target_date_key in secured_dates:
#             continue

#         print(f"\n[搶單觸發] 🎯 極速鎖定：{target_date_key} {meal_name} (名額: {quota})")
#         clicked_bowl = False

#         time.sleep(0.5) 

#         # 🛡️ 視覺防禦判定（檢測黃色底色）
#         try:
#             date_rows = driver.find_elements(By.XPATH, f"//*[contains(text(), '{date_str}')]")
#             for d_elem in date_rows:
#                 row_container = d_elem.find_element(
#                     By.XPATH, 
#                     "./ancestor::div[contains(@class, 'card-header') or contains(@class, 'header') or contains(@style, 'pink') or count(.//button | .//svg | .//img) >= 3][1]"
#                 )
                
#                 is_yellow = driver.execute_script(r"""
#                     function isY(node) {
#                         if (!node) return false;
#                         var rgba = window.getComputedStyle(node).backgroundColor;
#                         var m = rgba.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/);
#                         if (m) {
#                             var r = parseInt(m[1]), g = parseInt(m[2]), b = parseInt(m[3]);
#                             return (r > 190 && g > 190 && (r - b > 15));
#                         }
#                         return false;
#                     }
#                     var elem = arguments[0];
#                     return isY(elem) || isY(elem.parentElement) || (elem.firstElementChild ? isY(elem.firstElementChild) : false);
#                 """, row_container)

#                 if is_yellow:
#                     print(f"⏩ [視覺判定] {date_str} 呈現黃色底（已有訂單），自動略過！")
#                     secured_dates.add(target_date_key)
#                     clicked_bowl = "SKIP"
#                     break

#                 clickables = row_container.find_elements(By.XPATH, ".//button | .//*[name()='svg'] | .//img | .//i | .//span[contains(@class, 'btn')]")
#                 if len(clickables) >= 3:
#                     if safe_click(driver, clickables[2]):
#                         clicked_bowl = True
#                         print(f"[步驟 1] 👉 成功點擊 {date_str} 麵碗，等待彈窗...")
#                         break
#         except Exception:
#             pass

#         if clicked_bowl == "SKIP":
#             continue

#         if not clicked_bowl and date_str:
#             try:
#                 noodle_icon = driver.find_element(By.XPATH, f"(//*[contains(text(), '{date_str}')]/following::*[(self::button or self::img or name()='svg') and not(contains(@class, 'arrow'))])[3]")
#                 if safe_click(driver, noodle_icon):
#                     clicked_bowl = True
#                     print(f"[步驟 1] 👉 成功點擊 {date_str} 麵碗，等待彈窗...")
#             except Exception:
#                 pass

#         if not clicked_bowl:
#             continue

#         # ⚡ 動態攔截彈窗與防退訂機制（防護第二道防線）
#         try:
#             wait = WebDriverWait(driver, 3)
#             wait.until(EC.presence_of_all_elements_located((By.XPATH, "//button[contains(text(), 'Accept') or contains(text(), '確定') or contains(text(), 'Cancel')]")))
            
#             time.sleep(0.3) 
#             modal_text = driver.find_element(By.TAG_NAME, "body").text
            
#             if "是否取消" in modal_text or "確定要取消" in modal_text:
#                 print(f"🛑 [防禦攔截] 發現 {date_str} 已有訂單 (跳出取消視窗)！立即中斷操作並關閉視窗。")
#                 cancel_btns = driver.find_elements(By.XPATH, "//button[contains(text(), 'Cancel') or contains(text(), '取消')]")
#                 for cbtn in cancel_btns:
#                     if cbtn.is_displayed():
#                         safe_click(driver, cbtn)
#                         break
#                 secured_dates.add(target_date_key)
#                 continue
            
#             accept_btns = driver.find_elements(By.XPATH, "//button[contains(text(), 'Accept') or contains(text(), '確定')]")
#             for abtn in accept_btns:
#                 if abtn.is_displayed():
#                     safe_click(driver, abtn)
#                     print(f"[步驟 2] 👉 成功點擊彈窗【Accept】按鈕")
#                     break

#             for _ in range(15):
#                 page_after = driver.find_element(By.TAG_NAME, "body").text
#                 if "數量不足" in page_after:
#                     print(f"❌ 搶單失敗：{date_str} 名額被極限秒殺。")
#                     break
#                 elif "吃麵" in page_after:
#                     print(f"🎉 搶單成功：{date_str} {meal_name}")
#                     secured_dates.add(target_date_key)
#                     success_orders.append(f"{date_str} {meal_name}")
#                     break
#                 time.sleep(0.1)

#         except TimeoutException:
#             print("[下單異常]: TimeoutException - 系統彈跳視窗未跳出，可能網頁反應延遲。")
#         except Exception as e:
#             error_type = type(e).__name__
#             print(f"[下單異常]: {error_type} - {e}")

#     return available_meals, success_orders

# def main():
#     username = os.getenv("EIP_USER")
#     password = os.getenv("EIP_PASS")

#     if not username or not password:
#         return

#     # ⚡ 效能最佳化啟動參數
#     chrome_options = Options()
#     chrome_options.add_argument("--headless=new")
#     chrome_options.add_argument("--no-sandbox")
#     chrome_options.add_argument("--disable-dev-shm-usage")
#     chrome_options.add_argument("--disable-gpu")
#     chrome_options.add_argument("--window-size=1280,800")
#     prefs = {"profile.managed_default_content_settings.images": 2, "profile.default_content_setting_values.notifications": 2}
#     chrome_options.add_experimental_option("prefs", prefs)
#     chrome_options.page_load_strategy = 'eager' 

#     service = Service(ChromeDriverManager().install())
#     driver = webdriver.Chrome(service=service, options=chrome_options)

#     try:
#         # 🛡️ 加入初次登入重試機制 (最多重試 3 次)
#         login_success = False
#         for attempt in range(3):
#             try:
#                 login_eip(driver, username, password)
#                 login_success = True
#                 break
#             except Exception as e:
#                 error_name = type(e).__name__
#                 print(f"⚠️ 初次登入延遲/失敗 (嘗試 {attempt+1}/3): {error_name}... 3 秒後重試")
#                 time.sleep(3)

#         if not login_success:
#             print("❌ EIP 系統登入失敗次數過多，終止本次腳本。")
#             return

#         meal_url = "https://eip2.sag.tw/SAGWeb/SAG/BookMeal"
#         print("⚡ 極速模式啟動中 (已加入所有安全防護與無盡巡檢)...")

#         max_checks = 5000
#         check_interval = 1.5 
#         last_notified_items = set()
#         secured_dates = set()

#         for i in range(1, max_checks + 1):
#             now_str = datetime.now(TAIPEI_TZ).strftime("%H:%M:%S")
            
#             # 🛡️ 內部迴圈錯誤攔截（不死鳥防護）
#             try:
#                 driver.get(meal_url)

#                 if "login" in driver.current_url.lower():
#                     print(f"[{now_str}] 偵測到登入狀態失效，嘗試重新登入...")
#                     login_eip(driver, username, password)
#                     driver.get(meal_url)

#                 available_meals, success_orders = check_and_auto_order(driver, TARGET_KEYWORDS, ALLOWED_DATES, secured_dates)

#                 if success_orders:
#                     success_text = f"🎉 **【⚡ 極速搶單成功！】**\n時間：`{now_str}`\n已為您搶下：\n" + "\n".join([f"> 🍜 **{m}**" for m in success_orders])
#                     send_discord_push(success_text)

#                 available_desc = [f"🍜 {m} (剩餘: {q})" for m, q in available_meals]
#                 current_set = set(available_desc)

#                 if available_desc and current_set != last_notified_items:
#                     alert_text = f"🔥 **【名額釋出】**\n時間：`{now_str}`\n釋出項目：\n" + "\n".join([f"> {item}" for item in available_desc])
#                     send_discord_push(alert_text)
#                     last_notified_items = current_set
#                 elif not available_desc:
#                     if i % 20 == 0:
#                         print(f"[{now_str}] 巡檢正常運作中... 第 {i}/{max_checks} 次")

#                 time.sleep(check_interval)

#             except Exception as loop_e:
#                 error_name = type(loop_e).__name__
#                 print(f"[{now_str}] ⚠️ 第 {i} 次巡檢發生單次異常 ({error_name})，將於 3 秒後自動重試...")
#                 time.sleep(3) 

#     except Exception as e:
#         print(f"❌ 嚴重異常，程式中止: {e}")
#         send_discord_push(f"⚠️ **訂餐搶單腳本嚴重異常**: `{e}`")
#     finally:
#         driver.quit()

# if __name__ == "__main__":
#     main()


#穩定搶單版本(選擇葷素食後可切換) 實測結果搶完偵測均剩1碗 經1周測試100%成功率 但速度稍微慢些 沒有高速版那麼快
# import os
# import time
# import re
# import requests
# from datetime import datetime, timezone, timedelta
# from selenium import webdriver
# from selenium.webdriver.chrome.service import Service
# from selenium.webdriver.chrome.options import Options
# from selenium.webdriver.common.by import By
# from selenium.webdriver.support.ui import WebDriverWait
# from selenium.webdriver.support import expected_conditions as EC
# from webdriver_manager.chrome import ChromeDriverManager
# from selenium.common.exceptions import TimeoutException

# TAIPEI_TZ = timezone(timedelta(hours=8))

# # ==================== 🎯 搶單目標設定 ====================
# TARGET_KEYWORDS = [""]
# ALLOWED_DATES = ["11-03", "11-09", "11-10", "11-11", "11-12", "11-13"] 
# # ========================================================

# def send_discord_push(text):
#     webhook_url = os.getenv("DISCORD_WEBHOOK_URL")
#     if not webhook_url:
#         return
#     try:
#         requests.post(webhook_url, json={"content": text}, timeout=5)
#     except Exception:
#         pass

# def safe_click(driver, element):
#     try:
#         driver.execute_script("""
#             var elem = arguments[0];
#             if (elem.click) {
#                 elem.click();
#             } else if (elem.parentElement && elem.parentElement.click) {
#                 elem.parentElement.click();
#             } else {
#                 var evt = new MouseEvent('click', { bubbles: true, cancelable: true, view: window });
#                 elem.dispatchEvent(evt);
#             }
#         """, element)
#         return True
#     except Exception:
#         try:
#             element.click()
#             return True
#         except Exception:
#             return False

# def login_eip(driver, username, password):
#     login_url = "https://eip2.sag.tw/SAGWeb/pages/authentication/login-v1"
#     driver.get(login_url)
    
#     wait = WebDriverWait(driver, 20)
#     user_inputs = wait.until(EC.presence_of_all_elements_located((By.CSS_SELECTOR, "input[type='text'], input[name*='user'], input[id*='user']")))
#     user_inputs[0].clear()
#     user_inputs[0].send_keys(username)

#     pass_inputs = driver.find_elements(By.CSS_SELECTOR, "input[type='password']")
#     pass_inputs[0].clear()
#     pass_inputs[0].send_keys(password)

#     buttons = driver.find_elements(By.CSS_SELECTOR, "button[type='submit'], button, input[type='submit']")
#     for btn in buttons:
#         if any(w in btn.text for w in ["登入", "Login"]) or btn.get_attribute("type") == "submit":
#             safe_click(driver, btn)
#             break
#     time.sleep(2)

# def check_and_auto_order(driver, targets, allowed_dates, secured_dates):
#     # 🌟 關鍵修復 1：強制等待 2 秒，確保網頁 JS 完全初始化，按鈕已具備點擊功能
#     time.sleep(2.0)
    
#     # 切換至麵食分頁
#     try:
#         noodle_tabs = driver.find_elements(By.XPATH, "//*[text()='麵食' or contains(text(), '麵食')]")
#         for tab in noodle_tabs:
#             if tab.is_displayed():
#                 # 雙重點擊確保觸發
#                 safe_click(driver, tab)
#                 time.sleep(0.2)
#                 safe_click(driver, tab)
#                 break
#     except Exception:
#         pass
    
#     # 🌟 關鍵修復 2：點擊分頁後，等待 2 秒讓伺服器回傳麵食名額資料
#     time.sleep(2.0) 
    
#     body_text = driver.find_element(By.TAG_NAME, "body").text
#     lines = [line.strip() for line in body_text.split("\n") if line.strip()]

#     current_date = ""
#     parsed_items = []
#     available_meals = []
#     success_orders = []

#     for line in lines:
#         cleaned = line.replace("∞", "").strip()
#         date_match = re.search(r'(\d{2}-\d{2})\s*[一二三四五]', cleaned)
#         if date_match:
#             current_date = date_match.group(1)
#             continue
        
#         match = re.search(r'(\d+)\s*$', cleaned)
#         if match:
#             quota = int(match.group(1))
#             meal_name = cleaned[:match.start()].strip()
#             if meal_name:
#                 parsed_items.append((current_date, meal_name, quota))
#                 if quota > 0:
#                     # 過濾推播，只通知 ALLOWED_DATES 內的日期
#                     if allowed_dates and any(allowed in current_date for allowed in allowed_dates):
#                         available_meals.append((f"{current_date} {meal_name}", quota))

#     for date_str, meal_name, quota in parsed_items:
#         if quota <= 0:
#             continue
#         if allowed_dates and not any(allowed in date_str for allowed in allowed_dates):
#             continue
#         if not any(t in meal_name for t in targets):
#             continue

#         target_date_key = date_str if date_str else meal_name
#         if target_date_key in secured_dates:
#             continue

#         print(f"\n[搶單觸發] 🎯 極速鎖定：{target_date_key} {meal_name} (名額: {quota})")
#         clicked_bowl = False

#         time.sleep(0.5) 

#         try:
#             date_rows = driver.find_elements(By.XPATH, f"//*[contains(text(), '{date_str}')]")
#             for d_elem in date_rows:
#                 row_container = d_elem.find_element(
#                     By.XPATH, 
#                     "./ancestor::div[contains(@class, 'card-header') or contains(@class, 'header') or contains(@style, 'pink') or count(.//button | .//svg | .//img) >= 3][1]"
#                 )
                
#                 clickables = row_container.find_elements(By.XPATH, ".//button | .//*[name()='svg'] | .//img | .//i | .//span[contains(@class, 'btn')]")
#                 if len(clickables) >= 3:
#                     if safe_click(driver, clickables[2]):
#                         clicked_bowl = True
#                         print(f"[步驟 1] 👉 成功點擊 {date_str} 麵碗，等待彈窗...")
#                         break
#         except Exception:
#             pass

#         if not clicked_bowl and date_str:
#             try:
#                 noodle_icon = driver.find_element(By.XPATH, f"(//*[contains(text(), '{date_str}')]/following::*[(self::button or self::img or name()='svg') and not(contains(@class, 'arrow'))])[3]")
#                 if safe_click(driver, noodle_icon):
#                     clicked_bowl = True
#                     print(f"[步驟 1] 👉 成功點擊 {date_str} 麵碗，等待彈窗...")
#             except Exception:
#                 pass

#         if not clicked_bowl:
#             continue

#         # ⚡ 彈窗防護：支援新訂單與自動換餐
#         try:
#             wait = WebDriverWait(driver, 3)
#             wait.until(EC.presence_of_all_elements_located((By.XPATH, "//button[contains(text(), 'Accept') or contains(text(), '確定') or contains(text(), 'Cancel')]")))
            
#             time.sleep(0.3) 
#             modal_text = driver.find_element(By.TAG_NAME, "body").text
            
#             if "取消" in modal_text:
#                 print(f"🛑 [防禦攔截] 發現 {date_str} 已是【麵食】訂單！安全撤退並關閉視窗。")
#                 cancel_btns = driver.find_elements(By.XPATH, "//button[contains(text(), 'Cancel') or contains(text(), '取消')]")
#                 for cbtn in cancel_btns:
#                     if cbtn.is_displayed():
#                         safe_click(driver, cbtn)
#                         break
#                 secured_dates.add(target_date_key)
#                 continue
            
#             accept_btns = driver.find_elements(By.XPATH, "//button[contains(text(), 'Accept') or contains(text(), '確定')]")
#             for abtn in accept_btns:
#                 if abtn.is_displayed():
#                     safe_click(driver, abtn)
#                     if "改" in modal_text:
#                         print(f"[步驟 2] 👉 成功點擊彈窗【Accept】按鈕 (自動換餐模式)")
#                     else:
#                         print(f"[步驟 2] 👉 成功點擊彈窗【Accept】按鈕 (新訂單模式)")
#                     break

#             for _ in range(15):
#                 page_after = driver.find_element(By.TAG_NAME, "body").text
#                 if "數量不足" in page_after:
#                     print(f"❌ 搶單失敗：{date_str} 名額被極限秒殺。")
#                     break
#                 elif "吃麵" in page_after:
#                     print(f"🎉 搶單/換餐成功：{date_str} {meal_name}")
#                     secured_dates.add(target_date_key)
#                     success_orders.append(f"{date_str} {meal_name}")
#                     break
#                 time.sleep(0.1)

#         except TimeoutException:
#             print("[下單異常]: TimeoutException - 系統彈跳視窗未跳出，可能網頁反應延遲。")
#         except Exception as e:
#             error_type = type(e).__name__
#             print(f"[下單異常]: {error_type} - {e}")

#     return available_meals, success_orders

# def main():
#     username = os.getenv("EIP_USER")
#     password = os.getenv("EIP_PASS")

#     if not username or not password:
#         return

#     print("🚀 步驟 1: 正在初始化 Chrome 瀏覽器環境...")
#     chrome_options = Options()
#     chrome_options.add_argument("--headless=new")
#     chrome_options.add_argument("--no-sandbox")
#     chrome_options.add_argument("--disable-dev-shm-usage")
#     chrome_options.add_argument("--disable-gpu")
#     chrome_options.add_argument("--window-size=1280,800")
#     prefs = {"profile.managed_default_content_settings.images": 2, "profile.default_content_setting_values.notifications": 2}
#     chrome_options.add_experimental_option("prefs", prefs)
#     chrome_options.page_load_strategy = 'eager' 

#     service = Service(ChromeDriverManager().install())
#     driver = webdriver.Chrome(service=service, options=chrome_options)
    
#     driver.set_page_load_timeout(30)

#     try:
#         print("🌐 步驟 2: 準備連線並登入 EIP 系統...")
#         login_success = False
#         for attempt in range(3):
#             try:
#                 login_eip(driver, username, password)
#                 login_success = True
#                 break
#             except Exception as e:
#                 error_name = type(e).__name__
#                 print(f"⚠️ 登入失敗或網頁載入逾時 (嘗試 {attempt+1}/3): {error_name}... 3 秒後重試")
#                 time.sleep(3)

#         if not login_success:
#             print("❌ EIP 系統登入失敗次數過多，終止本次腳本。")
#             return

#         meal_url = "https://eip2.sag.tw/SAGWeb/SAG/BookMeal"
#         print("⚡ 步驟 3: 精準節奏版啟動中 (確保切換分頁 + 自動換餐 + 防干擾推播)...")

#         max_checks = 5000
#         check_interval = 1.5 
#         last_notified_items = set()
#         secured_dates = set()

#         for i in range(1, max_checks + 1):
#             now_str = datetime.now(TAIPEI_TZ).strftime("%H:%M:%S")
            
#             try:
#                 driver.get(meal_url)

#                 if "login" in driver.current_url.lower():
#                     print(f"[{now_str}] 偵測到登入狀態失效，嘗試重新登入...")
#                     login_eip(driver, username, password)
#                     driver.get(meal_url)

#                 available_meals, success_orders = check_and_auto_order(driver, TARGET_KEYWORDS, ALLOWED_DATES, secured_dates)

#                 if success_orders:
#                     success_text = f"🎉 **【⚡ 搶單/換餐成功！】**\n時間：`{now_str}`\n已為您自動變更為：\n" + "\n".join([f"> 🍜 **{m}**" for m in success_orders])
#                     send_discord_push(success_text)

#                 available_desc = [f"🍜 {m} (剩餘: {q})" for m, q in available_meals]
#                 current_set = set(available_desc)

#                 if available_desc and current_set != last_notified_items:
#                     alert_text = f"🔥 **【名額釋出】**\n時間：`{now_str}`\n釋出項目：\n" + "\n".join([f"> {item}" for item in available_desc])
#                     send_discord_push(alert_text)
#                     last_notified_items = current_set
#                 elif not available_desc:
#                     if i % 20 == 0:
#                         print(f"[{now_str}] 巡檢正常運作中... 第 {i}/{max_checks} 次")

#                 time.sleep(check_interval)

#             except Exception as loop_e:
#                 error_name = type(loop_e).__name__
#                 print(f"[{now_str}] ⚠️ 第 {i} 次巡檢發生單次異常 ({error_name})，將於 3 秒後自動重試...")
#                 time.sleep(3) 

#     except Exception as e:
#         print(f"❌ 嚴重異常，程式中止: {e}")
#         send_discord_push(f"⚠️ **訂餐搶單腳本嚴重異常**: `{e}`")
#     finally:
#         driver.quit()

# if __name__ == "__main__":
#     main()


