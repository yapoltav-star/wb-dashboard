"""Private, one-account browser. Interactive access via loopback over SSH only."""
import os, re, time, subprocess, tempfile, urllib.request, urllib.error
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from playwright.sync_api import sync_playwright

MSK=ZoneInfo('Europe/Moscow')
PROFILE=Path('/data/profile')
URL='https://seller.wildberries.ru/remains-analytics/history-remains'
UPLOAD='https://www.wbdashboard.ru/api/mkeeper/import'
TRIGGER=Path('/data/profile/login.request')
CHECK=PROFILE/'check.request'

def run(interactive):
    with sync_playwright() as pw:
        browser=pw.chromium.launch_persistent_context(str(PROFILE),channel='chromium',
            headless=False,no_viewport=True,accept_downloads=True,
            args=['--disable-extensions-except=/app/extension','--load-extension=/app/extension',
                  '--window-size=1360,820','--window-position=0,0','--disk-cache-size=31457280'])
        procs=[]
        try:
            page=browser.pages[0] if browser.pages else browser.new_page()
            if interactive:
                procs.append(subprocess.Popen(['x11vnc','-localhost','-nopw','-forever','-shared','-rfbport','5900','-no6','-quiet'],stderr=subprocess.DEVNULL))
                procs.append(subprocess.Popen(['websockify','--web','/usr/share/novnc','127.0.0.1:6080','127.0.0.1:5900'],stderr=subprocess.DEVNULL))
            try:
                page.goto(URL,wait_until='domcontentloaded',timeout=45000)
            except Exception:
                if not interactive:raise
            print('browser started; extension worker:',bool(browser.service_workers))
            if interactive:
                until=time.monotonic()+1200
                while time.monotonic()<until and not CHECK.exists():
                    page.wait_for_timeout(1000)
                if not CHECK.exists():return False
                CHECK.unlink()
                page.goto(URL,wait_until='domcontentloaded',timeout=45000)
            panel=page.locator('#mk-remains-analytics-tabs')
            panel.get_by_text('Остатки по складам',exact=True).first.click(timeout=55000)
            page.get_by_text('Без размеров',exact=True).last.click(timeout=25000)
            status=page.get_by_text(re.compile(r'Карточек:\s*[\d\s]+(?:/\s*\d+)?,\s*складов:\s*[1-9]')).last
            status.wait_for(timeout=180000)
            counts=re.findall(r'\d+',status.inner_text().replace('\xa0',''))
            if len(counts)==3 and counts[0]!=counts[1]:raise ValueError('incomplete')
            with page.expect_download(timeout=60000) as event:
                page.get_by_text('Скачать',exact=True).last.click()
            dl=event.value
            if dl.suggested_filename!='Остатки_519220.xlsx':raise ValueError('account')
            with tempfile.TemporaryDirectory() as tmp:
                file=Path(tmp)/'stock.xlsx'
                dl.save_as(file)
                req=urllib.request.Request(UPLOAD,data=file.read_bytes(),headers={
                    'Authorization':'Bearer '+os.environ['MK_UPLOAD_KEY'],
                    'Content-Type':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'})
                with urllib.request.urlopen(req,timeout=60) as resp:
                    if resp.status!=200 or b'"saved":true' not in resp.read():raise ValueError('import')
            print('stock snapshot saved')
            return True
        finally:
            for proc in procs:proc.terminate()
            browser.close()

def main():
    print('mkeeper ready, 07:00 Europe/Moscow')
    last=PROFILE/'last-success'
    attempts=0
    day=''
    while True:
        now=datetime.now(MSK)
        if day!=now.date().isoformat():
            day=now.date().isoformat()
            attempts=0
        interactive=TRIGGER.exists()
        done=last.exists() and last.read_text()==day
        due=now.hour==7 and now.minute>=attempts*10 and attempts<4 and not done
        if interactive or due or CHECK.exists():
            TRIGGER.unlink(missing_ok=True)
            CHECK.unlink(missing_ok=True)
            if due:attempts+=1
            try:
                if run(interactive):last.write_text(day)
            except Exception as exc:
                print(now.isoformat(),'failed',type(exc).__name__,getattr(exc,'code',''))
        time.sleep(3)
if __name__=='__main__':main()
