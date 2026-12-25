import os
import re
import time
import sqlite3
import threading
import requests
from datetime import datetime
from kivy.app import App
from kivy.clock import Clock
from kivy.metrics import dp
from kivy.core.window import Window
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.scrollview import ScrollView
from kivy.uix.label import Label
from kivy.uix.button import Button
from kivy.graphics import Color, RoundedRectangle
from kivy.utils import get_color_from_hex

Window.clearcolor = get_color_from_hex("#0B1120")

ROUTER_BASE = "http://192.168.8.1"
LOGIN_URL = f"{ROUTER_BASE}/script/dispatch?act=login"
HOME_DATA_URL = f"{ROUTER_BASE}/script/DoGetHomeData.cgi"
DEV_URL = f"{ROUTER_BASE}/script/DoGetDev.cgi?nop=0"
HASHED_PASS = "852215924354c7e703e5a4f52a6f05c4"
INTERVAL_SEC = 3
START_HOUR = 7
END_HOUR = 24

def parse_speed_to_mb(speed_str, seconds):
    if not speed_str:
        return 0.0
    clean = str(speed_str).replace("\\", "").strip().upper()
    match = re.search(r"([\d\.]+)\s*(B|KB|MB|GB)/S", clean)
    if not match:
        return 0.0
    val = float(match.group(1))
    unit = match.group(2)
    units = {"B": 1 / (1024 * 1024), "KB": 1 / 1024, "MB": 1.0, "GB": 1024.0}
    return val * units.get(unit, 0.0) * seconds

class StatCard(BoxLayout):
    def __init__(self, title, accent_hex, **kwargs):
        super().__init__(orientation='vertical', padding=[dp(8), dp(10)], spacing=dp(6), **kwargs)
        with self.canvas.before:
            Color(*get_color_from_hex("#1E293B"))
            self.bg = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(14)])
        self.bind(pos=self._update, size=self._update)
        self.lbl_title = Label(text=title, font_size='12sp', color=get_color_from_hex("#94A3B8"), size_hint_y=None, height=dp(22))
        self.lbl_val = Label(text="0", font_size='17sp', bold=True, color=get_color_from_hex(accent_hex))
        self.add_widget(self.lbl_title)
        self.add_widget(self.lbl_val)

    def _update(self, *args):
        self.bg.pos = self.pos
        self.bg.size = self.size

class DeviceRow(BoxLayout):
    def __init__(self, name, mac, ip, band, d_mb, m_mb, is_online, **kwargs):
        super().__init__(orientation='vertical', padding=[dp(14), dp(12)], spacing=dp(8), size_hint_y=None, height=dp(122), **kwargs)
        with self.canvas.before:
            Color(*get_color_from_hex("#1E293B"))
            self.bg = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(16)])
        self.bind(pos=self._update, size=self._update)

        clean_name = "".join(c for c in str(name) if 32 <= ord(c) < 127).strip() or f"Phone ({ip})"
        badge = "[color=#4ADE80]ONLINE[/color]" if is_online else "[color=#64748B]OFFLINE[/color]"

        top_row = BoxLayout(orientation='horizontal', size_hint_y=None, height=dp(26))
        lbl_name = Label(text=f"[b]{clean_name}[/b]", markup=True, font_size='15sp', color=get_color_from_hex("#38BDF8"), halign='left', valign='middle')
        lbl_name.bind(size=lbl_name.setter('text_size'))
        lbl_badge = Label(text=badge, markup=True, font_size='11sp', bold=True, size_hint_x=None, width=dp(75), halign='right', valign='middle')
        lbl_badge.bind(size=lbl_badge.setter('text_size'))
        top_row.add_widget(lbl_name)
        top_row.add_widget(lbl_badge)

        lbl_meta = Label(text=f"IP: {ip}  |  Band: {band}  |  MAC: {mac}", font_size='11sp', color=get_color_from_hex("#94A3B8"), size_hint_y=None, height=dp(22), halign='left', valign='middle')
        lbl_meta.bind(size=lbl_meta.setter('text_size'))

        d_str = f"{round(d_mb, 2)} MB" if d_mb < 1024 else f"{round(d_mb / 1024, 2)} GB"
        m_str = f"{round(m_mb, 2)} MB" if m_mb < 1024 else f"{round(m_mb / 1024, 2)} GB"
        bot_row = BoxLayout(orientation='horizontal', size_hint_y=None, height=dp(28))
        lbl_today = Label(text=f"Today: [b]{d_str}[/b]", markup=True, font_size='13sp', color=get_color_from_hex("#4ADE80"), halign='left', valign='middle')
        lbl_today.bind(size=lbl_today.setter('text_size'))
        lbl_month = Label(text=f"Month: [b]{m_str}[/b]", markup=True, font_size='13sp', color=get_color_from_hex("#C084FC"), halign='right', valign='middle')
        lbl_month.bind(size=lbl_month.setter('text_size'))
        bot_row.add_widget(lbl_today)
        bot_row.add_widget(lbl_month)

        self.add_widget(top_row)
        self.add_widget(lbl_meta)
        self.add_widget(bot_row)

    def _update(self, *args):
        self.bg.pos = self.pos
        self.bg.size = self.size
class RouterMonitorApp(App):
    def build(self):
        self.live_status = "Connecting to router 192.168.8.1..."
        self.live_color = "#38BDF8"
        self.online_macs = set()

        root = BoxLayout(orientation='vertical', padding=[dp(16), dp(16)], spacing=dp(12))
        header_bar = BoxLayout(orientation='horizontal', size_hint_y=None, height=dp(46), spacing=dp(10))
        lbl_title = Label(text="[b]Re-Link Monitor[/b]", markup=True, font_size='20sp', color=get_color_from_hex("#F8FAFC"), halign='left', valign='middle')
        lbl_title.bind(size=lbl_title.setter('text_size'))

        self.btn_pause = Button(text="PAUSE", font_size='13sp', bold=True, size_hint_x=None, width=dp(96), background_normal='', background_color=get_color_from_hex("#F59E0B"), color=get_color_from_hex("#0B1120"))
        self.btn_pause.bind(on_press=self.toggle_pause)
        self.sync_button()
        header_bar.add_widget(lbl_title)
        header_bar.add_widget(self.btn_pause)

        self.lbl_status = Label(text=self.live_status, font_size='12sp', color=get_color_from_hex(self.live_color), size_hint_y=None, height=dp(36), halign='left', valign='middle')
        self.lbl_status.bind(size=self.lbl_status.setter('text_size'))

        summary_grid = GridLayout(cols=3, spacing=dp(10), size_hint_y=None, height=dp(84))
        self.card_dev = StatCard("Devices", "#38BDF8")
        self.card_day = StatCard("Today Total", "#4ADE80")
        self.card_mon = StatCard("Month Total", "#C084FC")
        summary_grid.add_widget(self.card_dev)
        summary_grid.add_widget(self.card_day)
        summary_grid.add_widget(self.card_mon)

        lbl_list = Label(text="[b]Connected & Saved Devices:[/b]", markup=True, font_size='15sp', color=get_color_from_hex("#E2E8F0"), size_hint_y=None, height=dp(32), halign='left', valign='middle')
        lbl_list.bind(size=lbl_list.setter('text_size'))

        self.scroll = ScrollView()
        self.list_box = BoxLayout(orientation='vertical', size_hint_y=None, spacing=dp(10))
        self.list_box.bind(minimum_height=self.list_box.setter('height'))
        self.scroll.add_widget(self.list_box)

        root.add_widget(header_bar)
        root.add_widget(self.lbl_status)
        root.add_widget(summary_grid)
        root.add_widget(lbl_list)
        root.add_widget(self.scroll)

        threading.Thread(target=self.router_worker, daemon=True).start()
        Clock.schedule_interval(self.refresh_screen, 3)
        self.refresh_screen(0)
        return root

    def sync_button(self):
        if os.path.exists("paused.flag"):
            self.btn_pause.text = "RESUME"
            self.btn_pause.background_color = get_color_from_hex("#22C55E")
        else:
            self.btn_pause.text = "PAUSE"
            self.btn_pause.background_color = get_color_from_hex("#F59E0B")

    def toggle_pause(self, instance):
        if os.path.exists("paused.flag"):
            os.remove("paused.flag")
        else:
            with open("paused.flag", "w") as f:
                f.write("1")
        self.sync_button()
        self.refresh_screen(0)

    def router_worker(self):
        conn = sqlite3.connect("relink_usage.db", check_same_thread=False, timeout=10)
        c = conn.cursor()
        c.execute("CREATE TABLE IF NOT EXISTS usage_log (id INTEGER PRIMARY KEY AUTOINCREMENT, mac TEXT, device_name TEXT, ip TEXT, band TEXT, dl_mb REAL, ul_mb REAL, date_str TEXT, month_str TEXT)")
        conn.commit()
        session = requests.Session()

        def do_login():
            try:
                session.post(LOGIN_URL, data={"abcdef": HASHED_PASS}, timeout=4)
                return True
            except Exception:
                return False

        do_login()
        while True:
            t0 = time.time()
            now = datetime.now()
            if os.path.exists("paused.flag"):
                self.live_status = "PAUSED Manually (Previous data saved)"
                self.live_color = "#FBBF24"
                time.sleep(INTERVAL_SEC)
                continue
            if now.hour < START_HOUR or now.hour >= END_HOUR:
                self.live_status = "Night Sleep (12:00 AM - 07:00 AM)"
                self.live_color = "#94A3B8"
                time.sleep(5)
                continue
            try:
                session.get(f"{HOME_DATA_URL}?addd={int(time.time()*1000)}", timeout=3)
                res = session.get(f"{DEV_URL}&_={int(time.time()*1000)}", timeout=4)
                if res.status_code != 200 or "login" in res.text.lower():
                    if do_login():
                        session.get(f"{HOME_DATA_URL}?addd={int(time.time()*1000)}", timeout=3)
                        res = session.get(f"{DEV_URL}&_={int(time.time()*1000)}", timeout=4)
                data = res.json()
                dev_list = data if isinstance(data, list) else data.get("data", data.get("devlist", []))
                if isinstance(dev_list, dict):
                    dev_list = list(dev_list.values())
                today = now.strftime("%Y-%m-%d")
                month = now.strftime("%Y-%m")
                current_online = set()
                for dev in dev_list:
                    if not isinstance(dev, dict) or str(dev.get("active", "1")) != "1":
                        continue
                    mac = str(dev.get("mac", "")).strip() or f"IP_{dev.get('ipaddr', 'unknown')}"
                    current_online.add(mac)
                    name = dev.get("hostname") or dev.get("name") or f"Phone ({dev.get('ipaddr', '')})"
                    ip = dev.get("ipaddr", "-")
                    band = dev.get("band", "-")
                    dl_mb = parse_speed_to_mb(dev.get("downloadspeed", "0B/s"), INTERVAL_SEC)
                    ul_mb = parse_speed_to_mb(dev.get("uploadspeed", "0B/s"), INTERVAL_SEC)
                    c.execute("INSERT INTO usage_log (mac, device_name, ip, band, dl_mb, ul_mb, date_str, month_str) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (mac, name, ip, band, dl_mb, ul_mb, today, month))
                conn.commit()
                self.online_macs = current_online
                self.live_status = f"Connected | {len(current_online)} Online | {now.strftime('%H:%M:%S')}"
                self.live_color = "#4ADE80"
            except Exception as e:
                self.live_status = f"Router Error: {str(e)[:40]}"
                self.live_color = "#F87171"
            time.sleep(max(0.5, INTERVAL_SEC - (time.time() - t0)))

    def refresh_screen(self, dt):
        self.lbl_status.text = self.live_status
        self.lbl_status.color = get_color_from_hex(self.live_color)
        now = datetime.now()
        today = now.strftime("%Y-%m-%d")
        month = now.strftime("%Y-%m")
        try:
            conn = sqlite3.connect("relink_usage.db", timeout=5)
            c = conn.cursor()
            c.execute("SELECT SUM(dl_mb + ul_mb) FROM usage_log WHERE date_str=?", (today,))
            t_mb = c.fetchone()[0] or 0.0
            self.card_day.lbl_val.text = f"{round(t_mb, 2)} MB" if t_mb < 1024 else f"{round(t_mb / 1024, 2)} GB"
            c.execute("SELECT SUM(dl_mb + ul_mb) FROM usage_log WHERE month_str=?", (month,))
            m_mb = c.fetchone()[0] or 0.0
            self.card_mon.lbl_val.text = f"{round(m_mb, 2)} MB" if m_mb < 1024 else f"{round(m_mb / 1024, 2)} GB"
            c.execute("SELECT mac, MAX(device_name), MAX(ip), MAX(band), SUM(CASE WHEN date_str=? THEN dl_mb + ul_mb ELSE 0 END), SUM(dl_mb + ul_mb) FROM usage_log WHERE month_str=? GROUP BY mac ORDER BY 6 DESC", (today, month))
            rows = c.fetchall()
            self.card_dev.lbl_val.text = str(len(rows))
            self.list_box.clear_widgets()
            for mac, name, ip, band, d_mb, m_mb in rows:
                self.list_box.add_widget(DeviceRow(name, mac, ip or "-", band or "-", d_mb, m_mb, mac in self.online_macs))
            conn.close()
        except Exception:
            pass

if __name__ == '__main__':
    RouterMonitorApp().run()

