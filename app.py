#########################
# Developed BY : NEVURO #
#########################




import os
import platform
import subprocess
import json
import time
import logging
import signal
import sys
import argparse
from logging.handlers import RotatingFileHandler
import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry
from dotenv import load_dotenv

# ---------------------------------------------------------
# ENVIRONMENT CONFIGURATION
# ---------------------------------------------------------
load_dotenv()

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

CPU_THRESHOLD = float(os.getenv("CPU_THRESHOLD", 85.0))
RAM_THRESHOLD = float(os.getenv("RAM_THRESHOLD", 90.0))
DISK_THRESHOLD = float(os.getenv("DISK_THRESHOLD", 95.0))

# Validate thresholds are within valid range (0-100)
for name, val in [("CPU_THRESHOLD", CPU_THRESHOLD), ("RAM_THRESHOLD", RAM_THRESHOLD), ("DISK_THRESHOLD", DISK_THRESHOLD)]:
    if not 0 <= val <= 100:
        raise SystemExit(f"Invalid {name}={val}: threshold must be between 0 and 100")

# Telegram credentials are required. Without them the monitor runs, collects
# metrics and posts every report to /botNone/sendMessage, where it is lost.
MISSING_TELEGRAM = [
    name
    for name, value in (("TELEGRAM_BOT_TOKEN", BOT_TOKEN), ("TELEGRAM_CHAT_ID", CHAT_ID))
    if not value or not value.strip()
]
if MISSING_TELEGRAM:
    raise SystemExit(
        "Missing " + " and ".join(MISSING_TELEGRAM) + " in .env "
        "(copy .env.example to .env and fill it in): there is nowhere to send reports without them."
    )

# ---------------------------------------------------------
# LOGGER CONFIGURATION (With Rotation to prevent disk bloat)
# ---------------------------------------------------------
logger = logging.getLogger("SystemMonitor")
logger.setLevel(logging.INFO)

log_formatter = logging.Formatter("[%(asctime)s] [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")

# Max file size 2 MB, keeping 3 historical backup logs
log_file_handler = RotatingFileHandler("log.txt", mode="a", maxBytes=2*1024*1024, backupCount=3, encoding="utf-8")
log_file_handler.setFormatter(log_formatter)
log_file_handler.setLevel(logging.INFO)

console_handler = logging.StreamHandler()
console_handler.setFormatter(log_formatter)
console_handler.setLevel(logging.INFO)

logger.addHandler(log_file_handler)
logger.addHandler(console_handler)

# ---------------------------------------------------------
# SAFE IMPORTS (psutil and GPUtil)
# ---------------------------------------------------------
try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False
    logger.warning("psutil module is missing. Desktop metrics will be limited.")

try:
    import GPUtil
    HAS_GPUTIL = True
except ImportError:
    HAS_GPUTIL = False

# ---------------------------------------------------------
# NETWORK SESSION WITH RETRY RESILIENCE (singleton pattern)
# ---------------------------------------------------------
_http_session = None

def get_http_session():
    """Returns a requests Session with built-in retry logic (singleton)."""
    global _http_session
    if _http_session is None:
        _http_session = requests.Session()
        retries = Retry(
            total=3,
            backoff_factor=2,
            status_forcelist=[500, 502, 503, 504]
        )
        _http_session.mount("https://", HTTPAdapter(max_retries=retries))
    return _http_session

# ---------------------------------------------------------
# ALERT DECISION AND MESSAGE FORMAT
# ---------------------------------------------------------
def exceeds_threshold(value, threshold):
    """True when a metric has reached or passed its alert threshold.

    ">=" on purpose: a metric exactly at the configured threshold alerts, so a
    monitor set to 85 does not stay quiet at 85.
    """
    return value >= threshold


def format_percent(value):
    """Format a metric for an alert, dropping a trailing .0 (85, not 85.0)."""
    text = f"{float(value):.1f}"
    return text[:-2] if text.endswith(".0") else text


def format_threshold_alert(label, value):
    """The alert line written to the log when a metric crosses its threshold."""
    return f"HIGH {label} USAGE ALERT: {format_percent(value)}%"


# ---------------------------------------------------------
# HELPER FUNCTIONS
# ---------------------------------------------------------
def is_android():
    return "ANDROID_ROOT" in os.environ or "ANDROID_DATA" in os.environ

def detect_os():
    """Detects host operating system."""
    if is_android():
        return "Android", "📱 Android"
    
    sys_name = platform.system()
    if sys_name == "Windows":
        return "Windows", f"🪟 Windows ({platform.release()})"
    elif sys_name == "Linux":
        return "Linux", f"🐧 Linux ({platform.release()})"
    elif sys_name == "Darwin":
        return "macOS", f"🍎 macOS ({platform.mac_ver()[0]})"
    
    return sys_name, f"💻 {sys_name}"

# ---------------------------------------------------------
# ANDROID METRICS
# ---------------------------------------------------------
def get_android_battery():
    """Fetches Android battery status using sysfs, termux-api, or dumpsys."""
    capacity = None
    temp = None
    status = None

    # Method 1: Direct sysfs read
    power_supply_path = "/sys/class/power_supply/battery"
    if os.path.exists(power_supply_path):
        try:
            cap_file = os.path.join(power_supply_path, "capacity")
            if os.path.exists(cap_file):
                with open(cap_file, "r") as f:
                    capacity = f.read().strip() + "%"

            temp_file = os.path.join(power_supply_path, "temp")
            if os.path.exists(temp_file):
                with open(temp_file, "r") as f:
                    raw_temp = float(f.read().strip())
                    celsius = raw_temp / 10.0 if raw_temp > 100 else raw_temp
                    temp = f"{celsius:.1f}°C"

            status_file = os.path.join(power_supply_path, "status")
            if os.path.exists(status_file):
                with open(status_file, "r") as f:
                    status = f.read().strip()
        except Exception as e:
            logger.warning(f"Failed reading /sys battery files: {e}")

    # Method 2: Termux API fallback
    if not capacity:
        try:
            output = subprocess.check_output(["termux-battery-status"], timeout=3).decode("utf-8")
            data = json.loads(output)
            capacity = f"{data.get('percentage')}%"
            temp = f"{data.get('temperature'):.1f}°C"
            status = data.get('status')
        except Exception:
            pass

    # Method 3: Native dumpsys battery fallback
    if not capacity:
        try:
            output = subprocess.check_output(["dumpsys", "battery"], timeout=3).decode("utf-8")
            for line in output.splitlines():
                line = line.strip()
                if line.startswith("level:"):
                    capacity = line.split(":")[1].strip() + "%"
                elif line.startswith("temperature:"):
                    raw_temp = float(line.split(":")[1].strip())
                    temp = f"{raw_temp / 10.0:.1f}°C"
                elif line.startswith("status:"):
                    st_code = line.split(":")[1].strip()
                    status_map = {"2": "Charging", "3": "Discharging", "5": "Full"}
                    status = status_map.get(st_code, "Unknown")
        except Exception as e:
            logger.warning(f"dumpsys battery fallback failed: {e}")

    if capacity:
        status_str = f" ({status})" if status else ""
        temp_str = f" | Temp: {temp}" if temp else ""
        return f"🔋 *Battery:* {capacity}{status_str}{temp_str}"
    
    logger.warning("Battery permissions restricted or unavailable via all methods.")
    return "🔋 *Battery:* Restricted by OS"

def get_android_ram():
    """Reads /proc/meminfo directly on Android."""
    try:
        with open("/proc/meminfo", "r") as f:
            mem = {}
            for line in f:
                parts = line.split(":")
                if len(parts) == 2:
                    key = parts[0].strip()
                    val = parts[1].strip().split()[0]
                    mem[key] = int(val)
            
            total_gb = mem.get("MemTotal", 0) / (1024 * 1024)
            free_gb = mem.get("MemAvailable", mem.get("MemFree", 0)) / (1024 * 1024)
            used_gb = total_gb - free_gb
            percent = (used_gb / total_gb) * 100 if total_gb > 0 else 0
            
            if exceeds_threshold(percent, RAM_THRESHOLD):
                logger.warning(format_threshold_alert("RAM", percent))
            
            return f"{percent:.1f}% ({used_gb:.1f} GB / {total_gb:.1f} GB)"
    except Exception as e:
        logger.warning(f"Failed to read Android RAM: {e}")
        return "N/A"

def get_android_disk():
    """Reads internal storage capacity using df."""
    try:
        output = subprocess.check_output(["df", "-h", "/data"]).decode("utf-8")
        lines = output.strip().split("\n")
        if len(lines) >= 2:
            parts = lines[1].split()
            return f"{parts[4]} ({parts[2]} / {parts[1]})"
    except Exception as e:
        logger.warning(f"Failed to read Android disk: {e}")
    return "N/A"

def get_android_top_processes(limit=3):
    """Parses processes on Android via top command - more robust parsing."""
    try:
        output = subprocess.check_output(["top", "-n", "1", "-b"]).decode("utf-8", errors="replace")
        lines = output.strip().split("\n")
        procs = []
        
        for line in lines:
            # Skip header lines
            if line.startswith("User") or not line.strip():
                continue
            
            # Android 'top' format: PID USER PR NI VIRT RES SHR S CPU% MEM% TIME+ COMMAND
            parts = line.split(None, 11)  # Split max to get command name which may have spaces
            if len(parts) < 10:
                continue
            
            try:
                pid = parts[0]
                # Skip if PID is not numeric
                int(pid)  # validation
            except (ValueError, IndexError):
                continue
            
            # Get command name (last part after splitting by spaces)
            # The line format has columns, we take what seems like the command
            cmd_part = parts[-1] if parts else ""
            
            # Filter out known header/continuation lines
            if cmd_part in ("PID", "COMMAND", ""):
                continue
            
            procs.append(cmd_part)
            if len(procs) >= limit:
                break
        
        return "\n".join([f"  • `{p}`" for p in procs]) if procs else "  • No processes found"
    except Exception as e:
        logger.warning(f"Failed to fetch Android processes: {e}")
        return "  • Restricted / Permission Denied"

# ---------------------------------------------------------
# DESKTOP METRICS (When psutil is available)
# ---------------------------------------------------------
def get_cpu_temp():
    """Retrieves CPU temperatures safely."""
    if not HAS_PSUTIL:
        return "N/A"
    try:
        if hasattr(psutil, "sensors_temperatures"):
            temps = psutil.sensors_temperatures()
            for key in ['coretemp', 'k10temp', 'cpu_thermal', 'zenpower', 'acpitz']:
                if key in temps and temps[key]:
                    entries = temps[key]
                    core_temps = [f"{t.current:.1f}°C" for t in entries if t.current is not None]
                    if core_temps:
                        return " | ".join(core_temps[:4])
        
        if platform.system() == "Windows":
            import wmi
            w = wmi.WMI(namespace="root\\wmi")
            temp_info = w.MSAcpi_ThermalZoneTemperature()
            if temp_info:
                celsius = (temp_info[0].CurrentTemperature / 10.0) - 273.15
                return f"{celsius:.1f}°C"
    except Exception as e:
        logger.warning(f"CPU temperature read failure: {e}")
    return "N/A or Restricted"

def get_desktop_top_processes(limit=3):
    """Retrieves top process consumers via psutil."""
    if not HAS_PSUTIL:
        return "N/A", "N/A", 0
    
    processes = []
    for proc in psutil.process_iter(['pid', 'name', 'cpu_percent', 'memory_info']):
        try:
            p_info = proc.info
            p_info['memory_mb'] = p_info['memory_info'].rss / (1024 * 1024) if p_info['memory_info'] else 0
            processes.append(p_info)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            pass

    top_cpu = sorted(processes, key=lambda x: x['cpu_percent'], reverse=True)[:limit]
    top_ram = sorted(processes, key=lambda x: x['memory_mb'], reverse=True)[:limit]

    cpu_str = "\n".join([f"  • `{p['name']}`: {p['cpu_percent']}%" for p in top_cpu])
    ram_str = "\n".join([f"  • `{p['name']}`: {p['memory_mb']:.1f} MB" for p in top_ram])

    return cpu_str, ram_str, len(processes)

# ---------------------------------------------------------
# UPTIME CALCULATION
# ---------------------------------------------------------
def get_uptime():
    """Returns system uptime string."""
    if not HAS_PSUTIL:
        return "N/A"
    try:
        boot_time = psutil.boot_time()
        seconds = int(time.time() - boot_time)
        days, remainder = divmod(seconds, 86400)
        hours, remainder = divmod(remainder, 3600)
        minutes, _ = divmod(remainder, 60)
        
        if days > 0:
            return f"{days}d {hours}h {minutes}m"
        elif hours > 0:
            return f"{hours}h {minutes}m"
        else:
            return f"{minutes}m"
    except Exception:
        return "N/A"

def get_network_io():
    """Returns network I/O stats."""
    if not HAS_PSUTIL:
        return "N/A", "N/A"
    try:
        net = psutil.net_io_counters()
        return f"{bytes_to_human(net.bytes_sent)} sent, {bytes_to_human(net.bytes_recv)} recv", net.bytes_sent + net.bytes_recv
    except Exception as e:
        logger.warning(f"Failed to read network I/O: {e}")
        return "N/A", 0

def bytes_to_human(n):
    """Convert bytes to human-readable format."""
    suffixes = ['B', 'KB', 'MB', 'GB', 'TB']
    i = 0
    while n >= 1024 and i < len(suffixes) - 1:
        n /= 1024.0
        i += 1
    return f"{n:.1f} {suffixes[i]}"

def get_disk_io():
    """Returns disk I/O stats."""
    if not HAS_PSUTIL:
        return "N/A"
    try:
        disk = psutil.disk_io_counters()
        return f"{bytes_to_human(disk.read_bytes)} read, {bytes_to_human(disk.write_bytes)} written"
    except Exception as e:
        logger.warning(f"Failed to read disk I/O: {e}")
        return "N/A"

# ---------------------------------------------------------
# UNIFIED REPORT GENERATOR
# ---------------------------------------------------------
def generate_status_report(args):
    os_type, os_info = detect_os()

    # --- Android Branch ---
    if is_android() or not HAS_PSUTIL:
        ram_usage = get_android_ram()
        disk_usage = get_android_disk()
        top_procs = get_android_top_processes(3)
        battery_info = get_android_battery()

        # Use HTML parse mode - escape potential breaking characters
        safe_ram = ram_usage.replace("&", "&").replace("<", "<").replace(">", ">")
        safe_disk = disk_usage.replace("&", "&").replace("<", "<").replace(">", ">")
        safe_procs = top_procs.replace("&", "&").replace("<", "<").replace(">", ">")
        safe_battery = battery_info.replace("&", "&").replace("<", "<").replace(">", ">")

        report = (
            f"📊 <b>System Monitoring Report</b>\n"
            f"🖥️ <b>OS:</b> `{os_info}`\n"
            f"{safe_battery}\n\n"
            f"💾 <b>RAM:</b> {safe_ram}\n"
            f"💽 <b>Storage (/data):</b> {safe_disk}\n\n"
            f"🔥 <b>Active Processes:</b>\n{safe_procs}"
        )
        return report

    # --- Desktop PC Branch ---
    cpu_percent = psutil.cpu_percent(interval=0)  # Non-blocking, immediate return
    if exceeds_threshold(cpu_percent, CPU_THRESHOLD):
        logger.warning(format_threshold_alert("CPU", cpu_percent))

    cpu_cores = psutil.cpu_count(logical=True)
    cpu_temp = get_cpu_temp()

    ram = psutil.virtual_memory()
    if exceeds_threshold(ram.percent, RAM_THRESHOLD):
        logger.warning(format_threshold_alert("RAM", ram.percent))

    ram_usage = f"{ram.percent}% ({ram.used / (1024**3):.1f} GB / {ram.total / (1024**3):.1f} GB)"

    swap_info = ""
    if os_type in ["Linux", "Android"]:
        swap = psutil.swap_memory()
        swap_info = f"\n🔄 <b>Swap:</b> {swap.percent}% ({swap.used / (1024**3):.1f} GB / {swap.total / (1024**3):.1f} GB)" if swap.total > 0 else "\n🔄 <b>Swap:</b> None"

    try:
        disk_path = 'C:\\' if os_type == "Windows" else '/'
        disk = psutil.disk_usage(disk_path)
        if exceeds_threshold(disk.percent, DISK_THRESHOLD):
            logger.warning(format_threshold_alert("DISK", disk.percent))
        disk_usage = f"{disk.percent}% ({disk.used / (1024**3):.1f} GB / {disk.total / (1024**3):.1f} GB)"
    except Exception as e:
        logger.warning(f"Failed to retrieve disk usage: {e}")
        disk_usage = "N/A"

    top_cpu_str, top_ram_str, total_procs = get_desktop_top_processes(3)

    gpu_stats = "No GPU detected or not supported."
    if HAS_GPUTIL:
        try:
            gpus = GPUtil.getGPUs()
            if gpus:
                gpu_info = []
                for gpu in gpus:
                    gpu_info.append(
                        f"• {gpu.name}: {gpu.load * 100:.1f}% | VRAM: {gpu.memoryUsed}MB / {gpu.memoryTotal}MB ({gpu.temperature}°C)"
                    )
                gpu_stats = "\n".join(gpu_info)
        except Exception as e:
            logger.warning(f"GPU stats read failure: {e}")
            gpu_stats = "Unable to read GPU data."

    network_sent, network_recv = get_network_io()
    uptime = get_uptime()

    report = (
        f"📊 <b>System Monitoring Report</b>\n"
        f"🖥️ <b>OS:</b> `{os_info}`\n\n"
        f"⚙️ <b>CPU:</b> {cpu_percent}% ({cpu_cores} threads) | Temp: {cpu_temp}\n"
        f"💾 <b>RAM:</b> {ram_usage}{swap_info}\n"
        f"💽 <b>Disk:</b> {disk_usage}\n\n"
        f"🔗 <b>Network:</b> {network_sent}\n"
        f"⏱️ <b>Uptime:</b> {uptime}\n\n"
        f"🔥 <b>Top {args.limit} CPU Processes:</b>\n{top_cpu_str}\n\n"
        f"📈 <b>Top {args.limit} RAM Processes:</b>\n{top_ram_str}\n\n"
        f"🎮 <b>GPU:</b> {gpu_stats}\n"
        f"📦 <b>Total Processes:</b> {total_procs}"
    )

    return report

# Kept for backward compatibility - writes cleaned status to file
def write_status_to_file(status_text):
    """Writes the raw status report exclusively into status.txt."""
    try:
        # For HTML mode, still strip markup for plain text file
        clean_status = status_text.replace("&", "and").replace("<b>", "").replace("</b>", "").replace("<i>", "").replace("</i>", "").replace("<u>", "").replace("</u>", "").replace("`", "")
        with open("status.txt", "w", encoding="utf-8") as f:
            f.write(f"--- Updated: {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n")
            f.write(clean_status + "\n")
        logger.info("Latest status saved to status.txt")
    except Exception as e:
        logger.warning(f"Failed writing status to status.txt: {e}")

def send_telegram_message(message):
    """Sends status message to Telegram with retry resiliency."""
    if not BOT_TOKEN or not CHAT_ID:
        logger.warning("Skipping Telegram dispatch: BOT_TOKEN or CHAT_ID not set.")
        return

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHAT_ID,
        "text": message,
        "parse_mode": "HTML"
    }
    
    session = get_http_session()
    try:
        res = session.post(url, json=payload, timeout=10)
        if res.status_code != 200:
            logger.warning(f"Telegram API responded with status {res.status_code}: {res.text}")
        else:
            logger.info("Report successfully delivered to Telegram.")
    except Exception as e:
        logger.warning(f"Failed to send Telegram message after retries: {e}")

def run_monitoring_cycle(args):
    """Generates stats, updates status.txt, logs events to log.txt, and pushes to Telegram."""
    logger.info("Starting monitoring cycle...")
    
    stats = generate_status_report(args)
    write_status_to_file(stats)
    send_telegram_message(stats)

# Global flag for graceful shutdown
shutdown_requested = False

def signal_handler(signum, frame):
    global shutdown_requested
    shutdown_requested = True

# ---------------------------------------------------------
# MAIN ENTRY POINT
# ---------------------------------------------------------
if __name__ == "__main__":
    # Set up signal handlers for graceful shutdown
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    # Parse command-line arguments
    parser = argparse.ArgumentParser(description="System Monitoring Script")
    parser.add_argument("--interval", type=int, default=300, help="Interval between checks in seconds (default: 300)")
    parser.add_argument("--once", action="store_true", help="Run once and exit instead of looping")
    parser.add_argument("--limit", type=int, default=3, help="Number of top processes to show (default: 3)")
    args = parser.parse_args()
    
    # Reset shutdown flag
    shutdown_requested = False
    
    logger.info("🚀 Monitoring script initialized.")
    
    # Run immediate execution cycle on launch
    run_monitoring_cycle(args)
    
    # If --once flag, exit after first cycle
    if args.once:
        logger.info("Exiting after single cycle (--once flag set).")
        sys.exit(0)
    
    # Repeat every specified interval
    while not shutdown_requested:
        logger.info(f"Sleeping for {args.interval} seconds until next scheduled check...")
        # Sleep in chunks to allow responsive shutdown
        sleep_time = 0
        while sleep_time < args.interval and not shutdown_requested:
            chunk = min(args.interval - sleep_time, 10)  # Check every 10 seconds
            time.sleep(chunk)
            sleep_time += chunk
        
        if shutdown_requested:
            logger.info("Shutdown signal received, stopping monitoring cycle.")
            break
        
        run_monitoring_cycle(args)
    
    logger.info("Monitoring script terminated gracefully.")