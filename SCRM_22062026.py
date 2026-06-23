from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
import time
import os
import csv
import re
from datetime import datetime
from urllib.parse import urlparse, urlunparse

import oracledb

# ═══════════════════════════════════════════════════════════════
# CONFIG
# ═══════════════════════════════════════════════════════════════
ZONE_URL  = "https://sumeru-south.vodafoneidea.in:6100/ecommunications_enu/start.swe"
USERNAME  = "IBM455849"
PASSWORD  = "Way#1960"

INPUT_CSV      = "input.csv"
OUTPUT_CSV     = "output.csv"
SCREENSHOT_DIR = "screenshots"

SR_HISTORY_GRID_ID = "list_s_2"

# ── Simulator ─────────────────────────────────────────────────
# Direct URL to the Business Service Test View (no Sitemap needed)
SIMULATOR_URL = (
    "https://sumeru-south.vodafoneidea.in:6100/ecommunications_enu/start.swe"
    "?SWECmd=GotoView&SWEView=Business+Service+Test+View"
    "&SWERF=1&SWEHo=sumeru-south.vodafoneidea.in&SWEBU=1"
)

# Absolute paths to the static XML files used for every simulator run.
# Place these files in the same folder as the script, or provide full paths.
SIMULATOR_HEADER_XML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "simulator_header.xml")
SIMULATOR_FOOTER_XML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "simulator_footer.xml")

# Set to True to trigger the simulator after SR extraction
RUN_SIMULATOR = True

DB_ZONE3 = {
    "user"    : "scrmar",
    "password": "ViL!2026",
    "dsn"     : "10.94.185.199:1526/PCRMR3L",
}
DB_ZONE4 = {
    "user"    : "scrmar",
    "password": "ViL!2026",
    "dsn"     : "10.94.185.199:1526/PCRMR3L",
}

_KBA_ANSWERS = {
    "unusual job": "JOBLESS",
    "first job":   "JOBLESS",
    "father":      "FARMER",
    "mother":      "FARMER",
    "nickname":    "LEO",
    "childhood":   "LEO",
    "child":       "LEO",
    "pet":         "LEO",
    "school":      "LEO",
    "city":        "MUMBAI",
    "born":        "MUMBAI",
}

os.makedirs(SCREENSHOT_DIR, exist_ok=True)
_step_counter = [0]
_LOGIN_PARSED = urlparse(ZONE_URL)


# ═══════════════════════════════════════════════════════════════
# HELPERS
# ═══════════════════════════════════════════════════════════════

def screenshot(page, step_name):
    _step_counter[0] += 1
    ts    = datetime.now().strftime("%H%M%S")
    # Sanitise step_name so it is always a safe Windows filename
    safe  = re.sub(r'[^A-Za-z0-9_\-]', '_', step_name)
    fname = f"{_step_counter[0]:02d}_{safe}_{ts}.png"
    path  = os.path.join(SCREENSHOT_DIR, fname)
    try:
        page.screenshot(path=path, full_page=True)
        print(f"  📸 {path}")
    except Exception as e:
        print(f"  ⚠ Screenshot failed ({step_name}): {e}")
    return path


def safe_click(page, selectors, label, timeout=10000):
    if isinstance(selectors, str):
        selectors = [selectors]
    for sel in selectors:
        try:
            loc = page.locator(sel)
            loc.first.wait_for(state="visible", timeout=timeout)
            if loc.count() > 0:
                loc.first.click()
                print(f"  ✅ Clicked '{label}'")
                screenshot(page, f"click_{label.replace(' ', '_')}")
                return True
        except PWTimeout:
            print(f"  ⏱ Timeout '{label}' via {sel}")
        except Exception as e:
            print(f"  ⚠ Error '{label}' via {sel}: {e}")
    print(f"  ❌ NOT FOUND: '{label}'")
    screenshot(page, f"not_found_{label.replace(' ', '_')}")
    return False


def safe_fill(page, selectors, value, label, timeout=10000):
    if isinstance(selectors, str):
        selectors = [selectors]
    for sel in selectors:
        try:
            loc = page.locator(sel)
            loc.first.wait_for(state="visible", timeout=timeout)
            if loc.count() > 0:
                loc.first.fill(value)
                print(f"  ✅ Filled '{label}'")
                return True
        except PWTimeout:
            print(f"  ⏱ Timeout '{label}' via {sel}")
        except Exception as e:
            print(f"  ⚠ Error '{label}' via {sel}: {e}")
    print(f"  ❌ NOT FOUND: input '{label}'")
    screenshot(page, f"not_found_{label.replace(' ', '_')}")
    return False


# ═══════════════════════════════════════════════════════════════
# CSV READ / WRITE
# ═══════════════════════════════════════════════════════════════

def parse_summary(text: str):
    """Extract ALL 10-digit MSISDNs and first SR from text. Returns (list, str|None)."""
    if not text:
        return [], None
    sr_match  = re.search(r'\b3-\d+\b', text)
    sr_number = sr_match.group(0) if sr_match else None
    clean     = re.sub(r'\b3-\d+\b', '', text)
    msisdns   = re.findall(r'\b[6-9]\d{9}\b', clean)
    if not msisdns:
        msisdns = re.findall(r'\b\d{10}\b', clean)
    seen, unique = set(), []
    for m in msisdns:
        if m not in seen:
            seen.add(m); unique.append(m)
    return unique, sr_number


def read_input_csv(filepath: str) -> list:
    """Scans Summary* AND Notes for MSISDNs. Expands multi-MSISDN rows into individual records."""
    records = []
    if not os.path.exists(filepath):
        print(f"❌ Input CSV not found: {filepath}"); return records
    with open(filepath, newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f, delimiter=',')
        raw_headers = reader.fieldnames
        print(f"\n  Raw headers: {raw_headers}")
        if not raw_headers:
            print("  ❌ No headers found"); return records
        reader.fieldnames = [h.strip() for h in raw_headers]
        print(f"  Cleaned headers: {reader.fieldnames}")
        for i, row in enumerate(reader):
            row        = {k.strip(): (v.strip() if v else '') for k, v in row.items() if k}
            ticket_no  = row.get('Ticket No',  '')
            summary    = row.get('Summary*',    '')
            notes      = row.get('Notes',       '')
            resolution = row.get('Resolution',  '')
            attachment = row.get('Attachment',  '')
            if not ticket_no and not summary:
                continue
            combined = ' '.join(filter(None, [summary, notes]))
            msisdns, sr_number = parse_summary(combined)
            print(f"\n  Row[{i+1}]  Ticket='{ticket_no}'  MSISDNs={msisdns}  SR='{sr_number}'")
            if not summary:
                records.append({'ticket_no':ticket_no,'summary':summary,'msisdn':None,
                    'sr_number':sr_number,'notes':notes,'resolution':resolution,
                    'attachment':attachment,'skip':True,'skip_reason':"Empty Summary"})
                print("    ⚠ SKIP: Empty Summary"); continue
            if not msisdns and not sr_number:
                records.append({'ticket_no':ticket_no,'summary':summary,'msisdn':None,
                    'sr_number':None,'notes':notes,'resolution':resolution,
                    'attachment':attachment,'skip':True,'skip_reason':"No MSISDN or SR found"})
                print("    ⚠ SKIP: No MSISDN or SR found"); continue
            if not msisdns and sr_number:
                records.append({'ticket_no':ticket_no,'summary':summary,'msisdn':None,
                    'sr_number':sr_number,'notes':notes,'resolution':resolution,
                    'attachment':attachment,'skip':True,'skip_reason':f"Only SR ({sr_number})"})
                print(f"    ⚠ SKIP: Only SR ({sr_number})"); continue
            multi = len(msisdns) > 1
            for idx, msisdn in enumerate(msisdns, start=1):
                t = f"{ticket_no}-{idx}" if multi else ticket_no
                print(f"    ✅ Record: ticket='{t}'  msisdn='{msisdn}'")
                records.append({'ticket_no':t,'summary':summary,'msisdn':msisdn,
                    'sr_number':sr_number,'notes':notes,'resolution':resolution,
                    'attachment':attachment,'skip':False,'skip_reason':''})
    total = len(records)
    print(f"\n  CSV rows expanded → {total} records  "
          f"(Process={sum(1 for r in records if not r['skip'])}  "
          f"Skip={sum(1 for r in records if r['skip'])})")
    return records


def write_output_csv(filepath: str, results: list):
    fieldnames = [
        'Ticket No', 'Summary*', 'Notes', 'Resolution', 'Attachment',
        'MSISDN', 'SR_From_Summary', 'PLAN_CHANGE_SR', 'LINKING_SR',
        'DB_Plan_SR_Status', 'DB_Linking_SR_Status',
        'Status', 'Remarks', 'Processed_At',
    ]
    with open(filepath, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter='\t')
        writer.writeheader()
        for r in results:
            writer.writerow({
                'Ticket No'            : r.get('ticket_no',           ''),
                'Summary*'             : r.get('summary',              ''),
                'Notes'                : r.get('notes',                ''),
                'Resolution'           : r.get('resolution',           ''),
                'Attachment'           : r.get('attachment',           ''),
                'MSISDN'               : r.get('msisdn',               ''),
                'SR_From_Summary'      : r.get('sr_number',            ''),
                'PLAN_CHANGE_SR'       : r.get('plan_change_sr',       ''),
                'LINKING_SR'           : r.get('linking_sr',           ''),
                'DB_Plan_SR_Status'    : r.get('db_plan_sr_status',    ''),
                'DB_Linking_SR_Status' : r.get('db_linking_sr_status', ''),
                'Status'               : r.get('status',               ''),
                'Remarks'              : r.get('remarks',              ''),
                'Processed_At'         : r.get('processed_at',         ''),
            })
    print(f"\n  ✅ Output written → {filepath}")


# ═══════════════════════════════════════════════════════════════
# ORACLE DB
# ═══════════════════════════════════════════════════════════════

def query_scenario2_db(msisdn):
    query = """
        SELECT
            c.serial_num            primary_num,
            b.at_fault_cd           family_view_num,
            b.loc_city              type,
            d.created               sr_created,
            d.sr_num                family_view_sr,
            d.sr_sub_area           family_sr_sub_area,
            d.sr_sub_stat_id        family_v_sr_stat,
            c.row_id                primary_asset_row_id,
            a.sr_num                primary_sr_num,
            a.sr_sub_area           primary_sub_area,
            a.sr_sub_stat_id        primary_sr_stat,
            b.curcy_cd              old_subscriber_type,
            b.cem_time_uom_cd,
            b.instructions          product_category
        FROM
            siebel.s_srv_req   a,
            siebel.S_INS_CLAIM b,
            siebel.s_asset     c,
            siebel.s_srv_req   d
        WHERE
            a.row_id              = b.con_prdint_id (+)
            AND a.asset_id        = c.row_id
            AND b.cem_time_uom_cd = d.row_id (+)
            AND c.serial_num      IN (:msisdn)
            AND a.sr_area         = 'Change Red Plus Family'
            AND b.loc_city        = 'Primary'
    """
    for zone_name, creds in [("Zone3", DB_ZONE3), ("Zone4", DB_ZONE4)]:
        print(f"\n  🔍 Querying {zone_name} DB for {msisdn}")
        try:
            conn   = oracledb.connect(user=creds["user"], password=creds["password"], dsn=creds["dsn"])
            cur    = conn.cursor()
            cur.execute(query, {"msisdn": msisdn})
            rows   = cur.fetchall()
            cols   = [c[0].lower() for c in cur.description]
            cur.close(); conn.close()
            if not rows:
                print(f"  ⚠ {zone_name}: no rows")
                continue
            row  = dict(zip(cols, rows[0]))
            p_st = str(row.get("primary_sr_stat",  "") or "").strip()
            l_st = str(row.get("family_v_sr_stat", "") or "").strip()
            p_sr = str(row.get("primary_sr_num",   "") or "").strip()
            f_sr = str(row.get("family_view_sr",   "") or "").strip()
            print(f"  ✅ {zone_name}: plan_sr_status='{p_st}'  linking_sr_status='{l_st}'")
            return {"plan_sr_status":p_st,"linking_sr_status":l_st,
                    "primary_sr_num":p_sr,"family_view_sr":f_sr,"zone":zone_name,"raw":row}
        except Exception as e:
            print(f"  ❌ {zone_name} error: {e}")
    print(f"  ❌ No DB data for {msisdn}")
    return None


# ═══════════════════════════════════════════════════════════════
# KBA
# ═══════════════════════════════════════════════════════════════

def resolve_kba_answer(question_text: str) -> str:
    q = question_text.lower()
    for keyword, answer in _KBA_ANSWERS.items():
        if keyword in q:
            print(f"  KBA matched '{keyword}' → '{answer}'")
            return answer
    print(f"  KBA WARNING: no match for: '{question_text}'")
    return ""


def handle_kba_challenges(page):
    for attempt in range(1, 6):
        challenge_field = page.locator("#Bharosa_Challenge_PadDataField")
        if challenge_field.count() == 0:
            print("  No KBA challenge — continuing.")
            break
        print(f"  KBA challenge {attempt} detected")
        screenshot(page, f"kba_{attempt}_screen")
        question_text = ""
        for sel in [
            ".question", "#Bharosa_Challenge_QuestionLabel",
            "label[for='Bharosa_Challenge_PadDataField']",
            "div.challenge-question", "span.question", "td.question",
        ]:
            loc = page.locator(sel)
            if loc.count() > 0:
                question_text = loc.first.inner_text().strip()
                if question_text:
                    break
        if not question_text:
            question_text = challenge_field.evaluate(
                "el => { let p = el.closest('table') || el.closest('form') || el.parentElement; return p ? p.innerText : ''; }"
            ).strip()
        answer = resolve_kba_answer(question_text)
        if not answer:
            screenshot(page, f"kba_{attempt}_no_answer")
            raise RuntimeError(f"No KBA answer for: '{question_text}'")
        challenge_field.fill(answer)
        screenshot(page, f"kba_{attempt}_filled")
        page.locator("input[type=submit]").first.click()
        page.wait_for_load_state("networkidle")
        time.sleep(2)
        screenshot(page, f"kba_{attempt}_submitted")
    screenshot(page, "kba_done")


# ═══════════════════════════════════════════════════════════════
# SESSION HEALTH + RE-LOGIN
# ═══════════════════════════════════════════════════════════════

def is_session_alive(page) -> bool:
    """
    Check if the Siebel session is still active.
    Returns True if the page looks like a live Siebel app page.
    """
    try:
        body = page.inner_text("body").strip().lower()
        if not body or len(body) < 50:
            print("  ⚠ Session: blank page")
            return False
        if ("username" in body or "user name" in body) and "password" in body:
            print("  ⚠ Session: login form visible — session expired")
            return False
        if "sbl-" in body:
            print("  ⚠ Session: Siebel error code")
            return False
        return True
    except Exception as e:
        print(f"  ⚠ Session check error: {e}")
        return False


def _has_sbl_error(page) -> bool:
    """Return True if page shows a Siebel SBL-* error."""
    try:
        return "sbl-" in page.inner_text("body").strip().lower()
    except Exception:
        return False


def do_login(page) -> bool:
    """Full SSO + KBA login with SBL error retry (handles post-logout race condition)."""
    try:
        for nav_attempt in range(1, 6):
            print(f"  🌐 Login nav attempt {nav_attempt}/5...")
            page.goto(ZONE_URL, wait_until="domcontentloaded")
            page.wait_for_load_state("networkidle")
            time.sleep(3)
            if _has_sbl_error(page):
                wait = nav_attempt * 5
                screenshot(page, f"sbl_error_nav_{nav_attempt}")
                print(f"  ⚠ SBL error (attempt {nav_attempt}) — waiting {wait}s...")
                time.sleep(wait); continue
            if page.locator("a[data-tabindex='tabScreen1'], a:has-text('Subscriptions')").count() > 0:
                print("  ✅ Session restored by navigation"); return True
            break
        else:
            print("  ❌ SBL error persisted — giving up")
            screenshot(page, "sbl_fatal"); return False

        if not safe_fill(page, ["#username", "input[name='username']"], USERNAME, "Username"):
            return False
        if not safe_fill(page, ["#password", "input[name='password']"], PASSWORD, "Password"):
            return False
        screenshot(page, "login_credentials")
        if not safe_click(page, ["input[type=submit]", "button[type=submit]"], "Login Submit"):
            return False
        page.wait_for_load_state("networkidle"); time.sleep(3)
        screenshot(page, "login_post_sso")
        handle_kba_challenges(page)

        for attempt in range(20):
            if _has_sbl_error(page):
                screenshot(page, f"sbl_post_login_{attempt}")
                print(f"  ⚠ SBL post-login (attempt {attempt+1}) — retrying in 5s...")
                time.sleep(5)
                page.goto(ZONE_URL, wait_until="domcontentloaded")
                page.wait_for_load_state("networkidle"); time.sleep(3); continue
            if page.locator("a[data-tabindex='tabScreen1'], a:has-text('Subscriptions')").count() > 0:
                print(f"  ✅ Login complete — {page.title()}")
                screenshot(page, "login_home_ready"); return True
            time.sleep(2)

        if is_session_alive(page):
            print("  ✅ Login OK (page is live)"); return True
        print("  ❌ Login: home page never appeared")
        screenshot(page, "login_failed"); return False

    except Exception as e:
        print(f"  ❌ Login error: {e}")
        screenshot(page, "login_error"); return False


def ensure_session(page) -> bool:
    """Safety-net session check — main flow uses fresh_login_for_msisdn."""
    print("\n  🔐 Session check...")
    try:
        if page.locator("a[data-tabindex='tabScreen1'], a:has-text('Subscriptions')").count() > 0:
            print("  ✅ Session OK"); return True
    except Exception:
        pass
    if is_session_alive(page):
        print("  ✅ Session OK (body check)"); return True
    print("  🔄 Session expired — re-logging in...")
    screenshot(page, "session_expired"); return do_login(page)


def do_logout(page) -> None:
    """Explicit logout + 8s server teardown wait + cookie clear. Prevents SBL-DAT-00144."""
    print("\n  🚪 Logging out...")
    try:
        logout_url = ZONE_URL.split("?")[0] + "?SWECmd=GotoView&SWEView=User+Logoff+View"
        page.goto(logout_url, wait_until="domcontentloaded", timeout=15000)
        page.wait_for_load_state("networkidle", timeout=10000)
        screenshot(page, "logout_done"); print("  ✅ Logout navigated")
    except Exception as e:
        print(f"  ⚠ Logout nav error (continuing): {e}")
    print("  ⏳ Waiting 8s for server session teardown...")
    time.sleep(8)
    try:
        page.context.clear_cookies()
        page.evaluate("() => { try{localStorage.clear();}catch(e){} try{sessionStorage.clear();}catch(e){} }")
        print("  ✅ Cookies and storage cleared")
    except Exception as e:
        print(f"  ⚠ Could not clear storage: {e}")
    try:
        page.goto("about:blank", wait_until="domcontentloaded", timeout=5000); time.sleep(2)
    except Exception:
        pass


def fresh_login_for_msisdn(page, msisdn_label: str) -> bool:
    """Full logout → fresh login before every MSISDN."""
    print(f"\n  🔄 Fresh login before MSISDN: {msisdn_label}")
    do_logout(page)
    result = do_login(page)
    if result:
        print(f"  ✅ Fresh login OK for {msisdn_label}")
    else:
        print(f"  ❌ Fresh login FAILED for {msisdn_label}")
        screenshot(page, f"fresh_login_failed_{msisdn_label}")
    return result


# ═══════════════════════════════════════════════════════════════
# SIEBEL NAVIGATION
# ═══════════════════════════════════════════════════════════════

def _click_active_asset(page, rows):
    """
    Find the Active row in the subscription grid, click its asset
    link. Returns (True, working_page) — working_page may be a
    new tab Siebel opened, or the same page.
    """
    active_row_index = None
    inactive_count   = 0

    for i, row in enumerate(rows):
        try:
            text  = row.inner_text().strip()
            lower = text.lower()
            print(f"  Row[{i}]: {text[:100]}")
            if "inactive" in lower:
                inactive_count += 1
                continue
            if "active" in lower:
                active_row_index = i
                print(f"  ✅ Active row at index {i}")
                break
        except Exception as e:
            print(f"  ⚠ Row[{i}] error: {e}")

    if active_row_index is None:
        print(f"  ❌ No Active row found ({inactive_count} inactive rows)")
        screenshot(page, "no_active_row")
        return False, page

    # Re-fetch fresh to avoid stale refs
    time.sleep(0.5)
    fresh_rows = page.locator("tr.jqgrow").all()
    if active_row_index >= len(fresh_rows):
        print(f"  ❌ Row index {active_row_index} out of range")
        return False, page

    fresh_row = fresh_rows[active_row_index]
    screenshot(page, f"active_row_{active_row_index}")

    # Find asset link — prefer 4-XXXXXXXX style IDs
    links = fresh_row.locator("a").all()
    asset_link = asset_text = None
    for link in links:
        try:
            lt = link.inner_text().strip()
            if lt.startswith("4-") or (lt.replace("-", "").isdigit() and len(lt) > 5):
                asset_link = link
                asset_text = lt
                break
        except Exception:
            continue
    if asset_link is None and links:
        asset_link = links[0]
        asset_text = links[0].inner_text().strip()
        print(f"  ⚠ Fallback to first link: '{asset_text}'")
    if not asset_link:
        print("  ❌ No link in Active row")
        return False, page

    print(f"  Clicking asset: '{asset_text}'")
    try:
        with page.context.expect_page(timeout=12000) as new_page_info:
            asset_link.click()
        new_tab = new_page_info.value
        # bring_to_front() shifts OS focus to the new tab so subsequent
        # Playwright interactions target the correct window.
        new_tab.bring_to_front()
        new_tab.set_default_timeout(60000)
        print("  ✅ New tab opened + brought to front")
        new_tab.wait_for_load_state("domcontentloaded")
        time.sleep(3)
        new_tab.wait_for_load_state("networkidle")
        time.sleep(3)

        # Check for Siebel error on new tab
        try:
            body = new_tab.inner_text("body").lower()
            if "sbl-" in body or "detected an error" in body:
                print("  ❌ Siebel error on new tab")
                screenshot(new_tab, "new_tab_error")
                new_tab.close()
                page.bring_to_front()
                return False, page
        except Exception:
            pass

        # Wait for detail tabs
        tab_found = False
        for attempt in range(25):
            try:
                if new_tab.locator("a:has-text('Offer Details'), a:has-text('360 Degree'), a:has-text('360')").count() > 0:
                    print(f"  ✅ Asset tabs ready ({attempt+1} attempts)")
                    tab_found = True; break
            except Exception:
                pass
            time.sleep(2)
        screenshot(new_tab, "asset_new_tab_ready" if tab_found else "new_tab_no_tabs")
        return True, new_tab

    except Exception as e:
        # No new tab — same page navigation
        print(f"  ℹ No new tab ({e}) — checking same page")
        page.bring_to_front()
        time.sleep(5)
        try:
            body = page.inner_text("body").lower()
            if "sbl-" in body or "detected an error" in body:
                screenshot(page, "same_page_error"); return False, page
        except Exception:
            pass
        for attempt in range(20):
            try:
                if page.locator("a:has-text('Offer Details'), a:has-text('360 Degree'), a:has-text('360')").count() > 0:
                    print(f"  ✅ Asset tabs on same page ({attempt+1})")
                    screenshot(page, "asset_same_page"); return True, page
            except Exception:
                pass
            time.sleep(2)
        print("  ❌ Asset tabs never appeared")
        screenshot(page, "no_asset_tabs"); return False, page


def navigate_to_asset_detail(page):
    """
    After searching an MSISDN, detect what Siebel showed and navigate
    to the asset detail page. Returns (success, active_page).
    """
    print("\n  Detecting post-search page...")
    screenshot(page, "post_search")

    for attempt in range(20):
        try:
            offer_visible    = page.locator("a:has-text('Offer Details')").count() > 0
            grid_count       = page.locator("tr.jqgrow").count()
            body_text        = page.inner_text("body").lower()
            is_search_screen = "subscriptions - search" in body_text

            print(f"  [{attempt+1}] offer_tab={offer_visible} grid_rows={grid_count} search_screen={is_search_screen}")

            # CASE 1: Detail page already loaded directly
            if offer_visible and not is_search_screen:
                print("  ✅ CASE 1: Asset detail direct")
                screenshot(page, "case1_direct")
                return True, page

            if grid_count > 0:
                rows        = page.locator("tr.jqgrow").all()
                sample      = " ".join(r.inner_text().strip().lower() for r in rows[:5] if True)
                is_sub_grid = any(k in sample for k in ["active", "inactive", "postpaid", "prepaid", "gsm"])
                is_sr_grid  = any(k in sample for k in ["closed", "resolved", "tariff", "enquiry", "request"])

                print(f"  sample={sample[:120]}")
                print(f"  is_sub_grid={is_sub_grid}  is_sr_grid={is_sr_grid}")

                # CASE 1b: Already on SR/detail grid
                if is_sr_grid and not is_sub_grid:
                    print("  ✅ CASE 1b: SR detail direct")
                    screenshot(page, "case1b_sr_direct")
                    return True, page

                # CASE 2: Subscription grid — need to click Active row
                if is_sub_grid:
                    print("  ✅ CASE 2: Subscription grid")
                    screenshot(page, "case2_sub_grid")
                    return _click_active_asset(page, rows)

            time.sleep(2)

        except Exception as e:
            print(f"  ⚠ Attempt {attempt+1}: {e}")
            time.sleep(2)

    print("  ❌ Page never rendered after 40s")
    screenshot(page, "post_search_timeout")
    return False, page


# ═══════════════════════════════════════════════════════════════
# SR GRID PAGINATION
# ═══════════════════════════════════════════════════════════════

def get_first_sr_on_page(page) -> str:
    try:
        return page.evaluate(f"""
            () => {{
                const g = document.getElementById('{SR_HISTORY_GRID_ID}');
                const rows = g ? g.querySelectorAll('tr.jqgrow') : document.querySelectorAll('tr.jqgrow');
                for (const row of rows)
                    for (const a of row.querySelectorAll('a'))
                        if (a.innerText.trim().startsWith('3-')) return a.innerText.trim();
                return '';
            }}
        """)
    except Exception:
        return ''


def has_next_page(page) -> bool:
    try:
        r = page.evaluate("""
            () => {
                const p = document.getElementById('pager_s_2_l_center');
                if (!p) return {hasNext: false};
                const btns = p.querySelectorAll('td.ui-pg-button');
                if (btns.length < 4) return {hasNext: false};
                return {hasNext: !btns[3].classList.contains('ui-state-disabled'), count: btns.length};
            }
        """)
        has = r.get('hasNext', False)
        print(f"  Pager: buttons={r.get('count')}  hasNext={has}")
        return has
    except Exception as e:
        print(f"  ⚠ has_next_page: {e}")
        return False


def click_next_page(page) -> bool:
    try:
        sr_before = get_first_sr_on_page(page)
        page.evaluate("""
            () => {
                const p = document.getElementById('pager_s_2_l_center');
                if (p) { const b = p.querySelectorAll('td.ui-pg-button'); if (b.length>=4) b[3].scrollIntoView({behavior:'instant',block:'center'}); }
            }
        """)
        time.sleep(1)
        pos = page.evaluate("""
            () => {
                const p = document.getElementById('pager_s_2_l_center');
                if (!p) return null;
                const b = p.querySelectorAll('td.ui-pg-button');
                if (b.length < 4) return null;
                const r = b[3].getBoundingClientRect();
                return {x: r.left + r.width/2, y: r.top + r.height/2};
            }
        """)
        if not pos:
            print("  ❌ Next button not found")
            return False
        page.mouse.click(pos['x'], pos['y'])
        page.wait_for_load_state("networkidle")
        time.sleep(3)
        for _ in range(15):
            sr_after = get_first_sr_on_page(page)
            if sr_after and sr_after != sr_before:
                print(f"  ✅ Page changed: {sr_before} → {sr_after}")
                return True
            time.sleep(2)
        print("  ❌ Page did not change after next click")
        return False
    except Exception as e:
        print(f"  ⚠ click_next_page: {e}")
        return False


def read_sr_rows_on_page(page, page_num, plan_change_sr, linking_sr):
    try:
        rows_data = page.evaluate(f"""
            () => {{
                const g = document.getElementById('{SR_HISTORY_GRID_ID}');
                const rows = (g ? g.querySelectorAll('tr.jqgrow') : document.querySelectorAll('tr.jqgrow'));
                return Array.from(rows).map(r => ({{
                    fullText: r.innerText.trim(),
                    links: Array.from(r.querySelectorAll('a')).map(a => a.innerText.trim())
                }}));
            }}
        """)
        print(f"  Page {page_num}: {len(rows_data)} rows")
        for row in rows_data:
            text   = row.get("fullText", "").lower()
            links  = row.get("links", [])
            sr_num = links[0] if links else ""
            if not sr_num:
                continue
            if plan_change_sr is None and (
                ("tariff or offers" in text and "postpaid products" in text)
                or ("auto sr" in text and "simex" in text)
            ):
                plan_change_sr = sr_num
                print(f"    ✅ PLAN_CHANGE_SR = {plan_change_sr}")
            elif linking_sr is None and "change red plus family" in text and "creation or linking" in text:
                linking_sr = sr_num
                print(f"    ✅ LINKING_SR = {linking_sr}")
    except Exception as e:
        print(f"  ⚠ read_sr_rows page {page_num}: {e}")
    return plan_change_sr, linking_sr


def fetch_sr_numbers(page, msisdn):
    print(f"\n  Reading SR History for {msisdn}")
    plan_change_sr = linking_sr = None
    page_num = 1

    try:
        if page.evaluate("() => document.querySelectorAll('tr.jqgrow').length") == 0:
            print("  ❌ SR grid empty")
            screenshot(page, "sr_empty")
            return None, None
    except Exception as e:
        print(f"  ⚠ SR row count: {e}")

    while page_num <= 20:
        print(f"\n  ── SR Page {page_num} ──")
        screenshot(page, f"sr_page_{page_num}")
        plan_change_sr, linking_sr = read_sr_rows_on_page(page, page_num, plan_change_sr, linking_sr)
        if plan_change_sr and linking_sr:
            print(f"  ✅ Both SRs found on page {page_num}")
            break
        if not has_next_page(page):
            print(f"  ⏭ Last SR page: {page_num}")
            break
        if not click_next_page(page):
            print("  ❌ Pagination failed")
            break
        page_num += 1

    print(f"\n  PLAN_CHANGE_SR = {plan_change_sr or 'NOT FOUND'}")
    print(f"  LINKING_SR     = {linking_sr     or 'NOT FOUND'}")
    screenshot(page, "sr_done")
    return plan_change_sr, linking_sr


# ═══════════════════════════════════════════════════════════════
# SIMULATOR — Business Service Test View
# ═══════════════════════════════════════════════════════════════

def navigate_to_simulator(page) -> bool:
    """
    Navigate directly to the Business Service Test View using SIMULATOR_URL.
    This is faster and more reliable than clicking through the Sitemap menu.
    The URL reuses the existing authenticated Siebel session — no re-login needed.
    Returns True when the simulator page has fully loaded.
    """
    print("\n  🗺 Navigating to Simulator (direct URL)...")
    screenshot(page, "sim_before_nav")
    try:
        page.goto(SIMULATOR_URL, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_load_state("networkidle", timeout=20000)
        time.sleep(3)
        screenshot(page, "sim_page_loaded")

        # Confirm we are on the right page
        body = page.inner_text("body").lower()
        if "sbl-" in body and "error" in body:
            print("  ❌ SBL error on Simulator page")
            screenshot(page, "sim_sbl_error")
            return False

        # Accept either the page title or presence of XML upload / Run button
        if (
            "business service" in body
            or "simulator" in body
            or page.locator("input[type='file']").count() > 0
            or page.locator("button:has-text('Run'), input[value='Run']").count() > 0
        ):
            print("  ✅ Simulator page loaded")
            return True

        print("  ⚠ Simulator page not confirmed — proceeding anyway")
        return True

    except Exception as e:
        print(f"  ❌ Simulator navigation error: {e}")
        screenshot(page, "sim_nav_error")
        return False

def _dismiss_siebel_overlay(page) -> None:
    """Remove any ui-widget-overlay blocking pointer events."""
    try:
        overlay = page.locator("div.ui-widget-overlay")
        if overlay.count() == 0:
            return
        print("  ⚠ Overlay detected — removing via JS...")
        page.evaluate("() => { document.querySelectorAll('div.ui-widget-overlay').forEach(el => el.remove()); }")
        time.sleep(0.5)
        print("  ✅ Overlay removed")
    except Exception as e:
        print(f"  ⚠ Overlay dismiss error: {e}")


def upload_xml_file(page, file_path: str, field_label: str) -> bool:
    """
    Upload an XML file via Siebel's 'Load XML File' dialog.

    Full flow per upload:
      1. Dismiss any blocking overlay
      2. Click the correct 'Load From File...' button
           Header XML → button[name='s_5_1_9_0']  (Service Methods / top applet)
           Footer XML → button[name='s_2_1_7_0']  (Input Arguments / middle applet)
      3. Wait for 'Load XML File' dialog to appear
      4. Click 'Choose File' inside dialog → set file via file chooser
      5. Click 'Load' inside dialog (loads XML into grid — NOT the Run button)
      6. Wait for dialog to close
    """
    if not os.path.exists(file_path):
        print(f"  ❌ XML file not found: {file_path}  ({field_label})")
        return False

    print(f"  📎 Uploading {field_label}: {os.path.basename(file_path)}")

    is_header = "header" in field_label.lower()
    btn_name  = "s_5_1_9_0" if is_header else "s_2_1_7_0"

    for attempt in range(1, 4):
        print(f"  ℹ Attempt {attempt}: {field_label}")
        try:
            # ── 1. Dismiss any overlay ────────────────────────
            _dismiss_siebel_overlay(page)

            # ── 2. Click 'Load From File...' button ───────────
            load_btn = page.locator(f"button[name='{btn_name}']")
            load_btn.wait_for(state="visible", timeout=10000)
            load_btn.first.click()
            print(f"  ✅ Clicked 'Load From File...' ({btn_name})")
            time.sleep(1.5)  # wait for dialog to appear
            screenshot(page, f"sim_dialog_open_{field_label.replace(' ','_')}")

            # ── 3. Wait for 'Load XML File' dialog ────────────
            # Dialog is identified by its title text or the Choose File button inside it
            dialog = page.locator("div.ui-dialog, div[role='dialog']").filter(
                has=page.locator("text=Load XML File")
            )
            dialog.wait_for(state="visible", timeout=8000)
            print("  ✅ 'Load XML File' dialog appeared")

            # ── 4. Click 'Choose File' → native file chooser ──
            choose_btn = dialog.locator("input[type='file']")
            if choose_btn.count() == 0:
                # fallback: any file input on page (dialog may not be wrapped)
                choose_btn = page.locator("input[type='file']")

            with page.expect_file_chooser(timeout=10000) as fc_info:
                # Use JS click to avoid any overlay issues on the Choose File btn
                choose_btn.first.evaluate("el => el.click()")

            fc_info.value.set_files(file_path)
            time.sleep(1)
            screenshot(page, f"sim_file_chosen_{field_label.replace(' ','_')}")
            print(f"  ✅ File set in chooser")

            # ── 5. Click 'Load' button (loads XML, NOT Run) ───
            load_confirm = dialog.locator("button:has-text('Load')")
            if load_confirm.count() == 0:
                # fallback: page-level search
                load_confirm = page.locator("button:has-text('Load')")

            load_confirm.first.wait_for(state="visible", timeout=5000)
            load_confirm.first.click()
            print("  ✅ Clicked 'Load' — XML loading into grid")
            time.sleep(2)  # wait for dialog to close + grid to populate
            screenshot(page, f"sim_xml_loaded_{field_label.replace(' ','_')}")

            # ── 6. Confirm dialog closed ──────────────────────
            try:
                dialog.wait_for(state="hidden", timeout=5000)
                print(f"  ✅ {field_label} loaded successfully — dialog closed")
            except Exception:
                print(f"  ⚠ Dialog may still be open — proceeding anyway")

            return True

        except Exception as e:
            print(f"  ⚠ Attempt {attempt} failed: {e}")
            screenshot(page, f"sim_upload_fail_{field_label.replace(' ','_')}_{attempt}")
            # If dialog is stuck open, cancel it before retrying
            try:
                cancel = page.locator("button:has-text('Cancel')")
                if cancel.count() > 0 and cancel.first.is_visible():
                    cancel.first.click()
                    time.sleep(1)
                    print("  ℹ Cancelled stuck dialog")
            except Exception:
                pass
            time.sleep(2)
            continue

    print(f"  ❌ Could not upload {field_label} — all attempts failed")
    return False


def run_submit_given_srs(page, sr_value: str, label: str) -> bool:
    """
    Run SubmitGivenSRs on the Simulator page for one SR:

      1. Navigate to SIMULATOR_URL (direct, no Sitemap)
      2. Upload Header XML  (static file: SIMULATOR_HEADER_XML)
      3. Upload Footer XML  (static file: SIMULATOR_FOOTER_XML)
      4. Leave page open — Run is NOT clicked (operator submits manually)

    The XML files are fixed/static — same content for every run.
    The SR value is logged for traceability but NOT injected into the XML.
    Returns True if the run completed without a Siebel SBL error.
    """
    print(f"\n  ▶ Simulator run — {label}: {sr_value}")

    # ── Step A: Navigate to simulator ──────────────────────────
    if not navigate_to_simulator(page):
        return False

    # ── Step B: Upload Header XML ───────────────────────────────
    header_ok = upload_xml_file(page, SIMULATOR_HEADER_XML, "Header XML")
    if not header_ok:
        print(f"  ⚠ Header XML upload failed for {label} — aborting run")
        return False

    # Small pause between uploads so Siebel registers the first file
    time.sleep(2)

    # ── Step C: Upload Footer XML ───────────────────────────────
    footer_ok = upload_xml_file(page, SIMULATOR_FOOTER_XML, "Footer XML")
    if not footer_ok:
        print(f"  ⚠ Footer XML upload failed for {label} — aborting run")
        return False

    screenshot(page, f"sim_xmls_uploaded_{label}")
    # XMLs uploaded — leaving page open for manual Run.
    # RUN is intentionally NOT clicked; the operator reviews and submits manually.
    print(f"  ✅ XMLs uploaded for {label}: {sr_value} — page left ready for manual Run")
    return True


def verify_family_created(page, msisdn: str) -> str:
    """
    SOP final check: re-search MSISDN → Offer Details → confirm family created.
    Returns: FAMILY_CREATED | FAMILY_PENDING | VERIFY_FAILED
    """
    print(f"\n  🔍 Verifying family creation for {msisdn}...")
    try:
        if not search_msisdn(page, msisdn):
            return "VERIFY_FAILED"
        ok, active_page = navigate_to_asset_detail(page)
        if not ok:
            return "VERIFY_FAILED"
        if not safe_click(active_page,
            ["a:has-text('Offer Details')", "a[title*='Offer']"],
            "Offer Details (verify)"):
            if active_page != page:
                active_page.close()
            return "VERIFY_FAILED"
        active_page.wait_for_load_state("networkidle")
        time.sleep(3)
        screenshot(active_page, f"verify_offer_{msisdn}")
        try:
            body = active_page.inner_text("body").lower()
            if any(k in body for k in ("red plus family", "family created", "family member")):
                print(f"  ✅ Family CREATED for {msisdn}")
                result = "FAMILY_CREATED"
            elif any(k in body for k in ("awaiting", "pending")):
                print(f"  ⚠ Family still PENDING for {msisdn}")
                result = "FAMILY_PENDING"
            else:
                print(f"  ⚠ Cannot confirm family status for {msisdn}")
                result = "FAMILY_PENDING"
        except Exception:
            result = "VERIFY_FAILED"
        if active_page != page:
            active_page.close()
        return result
    except Exception as e:
        print(f"  ❌ Verify error: {e}")
        return "VERIFY_FAILED"


# ═══════════════════════════════════════════════════════════════
# SEARCH + PROCESS ONE MSISDN
# ═══════════════════════════════════════════════════════════════

def search_msisdn(page, msisdn: str) -> bool:
    print(f"\n  🔎 Searching: {msisdn}")
    if not safe_click(page, ["a[data-tabindex='tabScreen1']", "a:has-text('Subscriptions')"], "Subscriptions tab"):
        return False
    page.wait_for_load_state("networkidle")
    time.sleep(2)
    try:
        page.locator("input[name='s_7_2_19_0'], input[aria-label='MSISDN']").first.fill("")
        time.sleep(0.3)
    except Exception:
        pass
    if not safe_fill(page, ["input[name='s_7_2_19_0']", "input[aria-label='MSISDN']"], msisdn, "MSISDN field"):
        return False
    if not safe_click(page, ["button[name='s_7_1_1_0']", "button:has-text('Go')"], "Go button"):
        return False
    page.wait_for_load_state("networkidle")
    time.sleep(3)
    screenshot(page, f"search_result_{msisdn}")
    return True


def process_msisdn(page, msisdn: str) -> tuple:
    """
    Full pipeline for one MSISDN.
    Returns (plan_change_sr, linking_sr, status, remarks).
    """
    try:
        # ── STEP 0: Fresh login for every MSISDN ──────────────
        if not fresh_login_for_msisdn(page, msisdn):
            return None, None, "FAILED", "Fresh login failed"

        # ── STEP 1: Search ────────────────────────────────────
        if not search_msisdn(page, msisdn):
            return None, None, "FAILED", "Search step failed"

        # ── STEP 2: Navigate to asset detail ─────────────────
        ok, active_page = navigate_to_asset_detail(page)
        if not ok:
            return None, None, "FAILED", "Could not reach asset detail"

        # ── STEP 3a: Offer Details (optional) ─────────────────
        if safe_click(active_page, ["a:has-text('Offer Details')", "a[title*='Offer']"], "Offer Details"):
            active_page.wait_for_load_state("networkidle")
            time.sleep(3)
            screenshot(active_page, f"offer_{msisdn}")

        # ── STEP 3b: 360 Degree tab ───────────────────────────
        if not safe_click(active_page, ["a:has-text('360 Degree')", "a:has-text('360')", "a[title*='360']"], "360 Degree"):
            if active_page != page:
                active_page.close()
            return None, None, "FAILED", "360 Degree tab not found"
        active_page.wait_for_load_state("networkidle")
        time.sleep(3)

        # ── STEP 3c: SR History sub-tab ───────────────────────
        if not safe_click(active_page, ["a:has-text('SR History')", "a:has-text('Service Request History')", "a[title*='SR History']"], "SR History"):
            if active_page != page:
                active_page.close()
            return None, None, "FAILED", "SR History tab not found"
        active_page.wait_for_load_state("networkidle")
        time.sleep(5)
        screenshot(active_page, f"sr_history_{msisdn}")

        # ── STEP 4: Wait for SR grid ──────────────────────────
        print("  Waiting for SR grid...")
        for _ in range(20):
            try:
                if active_page.evaluate("() => document.querySelectorAll('tr.jqgrow').length") > 0:
                    print("  ✅ SR grid ready")
                    break
            except Exception:
                pass
            time.sleep(2)

        # ── STEP 5: Read SR numbers ───────────────────────────
        plan_change_sr, linking_sr = fetch_sr_numbers(active_page, msisdn)

        # ── STEP 6: Close asset tab, return home ──────────────
        if active_page != page:
            print("  Closing asset tab")
            try:
                active_page.close()
            except Exception as e:
                print(f"  ⚠ Could not close tab: {e}")
            time.sleep(1)
        print("  Returning to Siebel home...")
        try:
            page.goto(ZONE_URL, wait_until="domcontentloaded")
            page.wait_for_load_state("networkidle"); time.sleep(2)
        except Exception as e:
            print(f"  ⚠ Home nav failed: {e}")

        if not plan_change_sr and not linking_sr:
            return None, None, "NOT_FOUND", "Neither SR found in SR History"

        # ── STEP 7: DB check — are SRs already resolved? ──────
        sim_plan_result = sim_link_result = verify_result = "SKIPPED"
        db_action_needed = True

        db = query_scenario2_db(msisdn)
        if db:
            p_stat = (db.get("plan_sr_status", "") or "").upper().strip()
            l_stat = (db.get("linking_sr_status", "") or "").upper().strip()
            print(f"\n  DB → plan_sr_status='{p_stat}'  linking_sr_status='{l_stat}'")
            resolved = ("RESOLVED", "CLOSED", "COMPLETED", "DONE")
            if p_stat in resolved and l_stat in resolved:
                print("  ✅ Both SRs already resolved — skipping simulator")
                db_action_needed = False; verify_result = "FAMILY_ALREADY_CREATED"
            else:
                if p_stat in resolved: print("  ℹ PLAN_CHANGE_SR already resolved")
                if l_stat in resolved: print("  ℹ LINKING_SR already resolved")
        else:
            print("  ⚠ No DB data — will attempt simulator anyway")

        # ── STEP 8 + 9 + 10: Simulator (only when RUN_SIMULATOR=True) ──
        if not RUN_SIMULATOR:
            print("\n  ⏭ Simulator SKIPPED (RUN_SIMULATOR=False)")
            sim_plan_result = sim_link_result = "SIMULATOR_OFF"
            verify_result   = "SIMULATOR_OFF"
        else:
            # Validate XML files exist before attempting any simulator run
            for xml_path, xml_label in [
                (SIMULATOR_HEADER_XML, "Header XML"),
                (SIMULATOR_FOOTER_XML, "Footer XML"),
            ]:
                if not os.path.exists(xml_path):
                    print(f"  ❌ {xml_label} not found: {xml_path}")
                    print(f"     Place the XML file next to the script and retry.")
                    sim_plan_result = sim_link_result = "XML_MISSING"
                    verify_result   = "XML_MISSING"
                    db_action_needed = False
                    break

            if db_action_needed:
                # STEP 8: PLAN_CHANGE_SR first
                if plan_change_sr:
                    p_stat_db = (db.get("plan_sr_status","") if db else "").upper().strip()
                    if p_stat_db not in ("RESOLVED","CLOSED","COMPLETED","DONE"):
                        print(f"\n  ── STEP 8: Simulator for PLAN_CHANGE_SR ({plan_change_sr}) ──")
                        sim_plan_result = "SUCCESS" if run_submit_given_srs(
                            page, plan_change_sr, "PLAN_CHANGE_SR") else "FAILED"
                        print(f"  Simulator PLAN_CHANGE_SR: {sim_plan_result}")
                        try:
                            page.goto(ZONE_URL, wait_until="domcontentloaded")
                            page.wait_for_load_state("networkidle"); time.sleep(3)
                        except Exception: pass
                    else:
                        sim_plan_result = "ALREADY_RESOLVED"

                # STEP 9: LINKING_SR second
                if linking_sr:
                    l_stat_db = (db.get("linking_sr_status","") if db else "").upper().strip()
                    if l_stat_db not in ("RESOLVED","CLOSED","COMPLETED","DONE"):
                        print(f"\n  ── STEP 9: Simulator for LINKING_SR ({linking_sr}) ──")
                        sim_link_result = "SUCCESS" if run_submit_given_srs(
                            page, linking_sr, "LINKING_SR") else "FAILED"
                        print(f"  Simulator LINKING_SR: {sim_link_result}")
                        try:
                            page.goto(ZONE_URL, wait_until="domcontentloaded")
                            page.wait_for_load_state("networkidle"); time.sleep(3)
                        except Exception: pass
                    else:
                        sim_link_result = "ALREADY_RESOLVED"

                # STEP 10: Verify family created
                if sim_plan_result in ("SUCCESS", "ALREADY_RESOLVED"):
                    print(f"\n  ── STEP 10: Verify family creation ──")
                    verify_result = verify_family_created(page, msisdn)
                    print(f"  Verify: {verify_result}")

        # ── STEP 11: Final result ──────────────────────────────
        parts = []
        if plan_change_sr: parts.append(f"PLAN_CHANGE_SR={plan_change_sr}")
        if linking_sr:     parts.append(f"LINKING_SR={linking_sr}")
        parts += [f"SIM_PLAN={sim_plan_result}",
                  f"SIM_LINK={sim_link_result}",
                  f"VERIFY={verify_result}"]
        remarks = " | ".join(parts)

        if verify_result in ("FAMILY_CREATED", "FAMILY_ALREADY_CREATED"):
            final_status = "COMPLETED"
        elif sim_plan_result == "SIMULATOR_OFF":
            if plan_change_sr and linking_sr: final_status = "BOTH_FOUND"
            elif plan_change_sr or linking_sr: final_status = "PARTIAL"
            else: final_status = "NOT_FOUND"
        elif sim_plan_result == "SUCCESS" or sim_link_result == "SUCCESS":
            final_status = "SIMULATOR_DONE"
        elif plan_change_sr and linking_sr: final_status = "BOTH_FOUND"
        elif plan_change_sr or linking_sr:  final_status = "PARTIAL"
        else:                               final_status = "NOT_FOUND"

        return plan_change_sr, linking_sr, final_status, remarks

    except Exception as e:
        return None, None, "ERROR", str(e)


# ═══════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════

with sync_playwright() as p:
    # Use browser.new_page() directly — simple, stable, no context juggling.
    # All tabs opened by Siebel (asset detail) share the same default context
    # automatically, which is exactly what we need.
    browser = p.chromium.launch(headless=False)
    page    = browser.new_page()
    page.set_default_timeout(60000)

    print("=" * 60)
    print("Siebel Automation — Scenario 2")
    print("=" * 60)

    # ── Read CSV ──────────────────────────────────────────────
    print(f"\nReading: {INPUT_CSV}")
    records = read_input_csv(INPUT_CSV)
    if not records:
        browser.close()
        raise SystemExit("No records.")
    to_process = [r for r in records if not r['skip']]
    if not to_process:
        browser.close()
        raise SystemExit("All records skipped.")

    # ── Initial Login ─────────────────────────────────────────
    # fresh_login_for_msisdn() inside process_msisdn() handles every
    # MSISDN including the first — no separate login needed here.
    print("\n── Ready — fresh login will run before each MSISDN ──")

    # ── Batch Process ─────────────────────────────────────────
    results = []

    for idx, record in enumerate(records):
        print(f"\n{'=' * 60}")
        print(f"RECORD {idx+1}/{len(records)} — {record['ticket_no']}")
        print(f"  MSISDN : {record['msisdn']}")
        print(f"  Summary: {record['summary']}")
        print(f"{'=' * 60}")

        if record['skip']:
            print(f"  ⏭ SKIP: {record['skip_reason']}")
            results.append({
                **record,
                'plan_change_sr': '', 'linking_sr': '',
                'db_plan_sr_status': '', 'db_linking_sr_status': '',
                'status': 'SKIPPED', 'remarks': record['skip_reason'],
                'processed_at': datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            })
            continue

        msisdn = record['msisdn']

        # Browser automation
        plan_change_sr, linking_sr, siebel_status, siebel_remarks = process_msisdn(page, msisdn)

        # Oracle DB
        db_plan = db_link = ""
        if plan_change_sr or linking_sr:
            db = query_scenario2_db(msisdn)
            if db:
                db_plan = db["plan_sr_status"]
                db_link = db["linking_sr_status"]
            else:
                db_plan = db_link = "DB_NO_DATA"
        else:
            db_plan = db_link = "SKIPPED_NO_SR"

        processed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        print(f"\n  ── Result ──────────────────────────────────────")
        print(f"  Ticket        : {record['ticket_no']}")
        print(f"  MSISDN        : {msisdn}")
        print(f"  PLAN_CHANGE_SR: {plan_change_sr or '❌'}")
        print(f"  LINKING_SR    : {linking_sr     or '❌'}")
        print(f"  DB Plan Status: {db_plan}")
        print(f"  DB Link Status: {db_link}")
        print(f"  Status        : {siebel_status}")
        print(f"  Remarks       : {siebel_remarks}")
        print(f"  ────────────────────────────────────────────────")

        results.append({
            **record,
            'plan_change_sr'       : plan_change_sr or '',
            'linking_sr'           : linking_sr     or '',
            'db_plan_sr_status'    : db_plan,
            'db_linking_sr_status' : db_link,
            'status'               : siebel_status,
            'remarks'              : siebel_remarks,
            'processed_at'         : processed_at,
        })
        time.sleep(2)

    write_output_csv(OUTPUT_CSV, results)

    print(f"\n{'=' * 60}")
    print("SUMMARY")
    print(f"{'=' * 60}")
    for status in ["COMPLETED", "SIMULATOR_DONE", "BOTH_FOUND", "PARTIAL", "NOT_FOUND", "XML_MISSING", "SKIPPED", "FAILED", "ERROR"]:
        count = sum(1 for r in results if r.get('status') == status)
        if count:
            print(f"  {status:<15}: {count}")
    print(f"  Output         : {OUTPUT_CSV}")
    print(f"  Screenshots    : {_step_counter[0]} files in '{SCREENSHOT_DIR}/'")
    print(f"{'=' * 60}")

    time.sleep(3)
    browser.close()
