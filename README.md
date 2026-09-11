# System Monitoring Script

A cross-platform system monitoring script that collects PC/Android metrics and sends reports to Telegram.

## What It Does

- **Collects system metrics**: CPU usage, RAM, disk space, GPU info, CPU temperature
- **Android support**: Battery status, RAM usage, storage info, active processes
- **Cross-platform**: Works on Windows, Linux, macOS, and Android
- **Telegram integration**: Sends formatted reports to your Telegram chat
- **Logging**: Rotating log files to prevent disk bloat
- **Alert thresholds**: Configurable CPU/RAM/Disk usage alerts

## Features

| Feature | Status |
|---------|--------|
| CPU monitoring | ✅ |
| RAM monitoring | ✅ |
| Disk space monitoring | ✅ |
| GPU monitoring (NVIDIA) | ✅ |
| Android battery | ✅ |
| Android RAM | ✅ |
| Android storage | ✅ |
| Android processes | ✅ |
| System uptime | ✅ |
| Network I/O | ✅ |
| Top processes | ✅ |
| Graceful shutdown (Ctrl+C) | ✅ |
| Threshold alerts | ✅ |
| HTML formatting for Telegram | ✅ |

## Prerequisites

- Python 3.8+
- Required packages (install via `requirements.txt`):
  ```bash
  pip install -r requirements.txt
  ```

## Configuration

1. Copy `.env.example` to `.env`:
   ```bash
   cp .env.example .env
   ```

2. Edit `.env` with your Telegram bot credentials:
   ```
   TELEGRAM_BOT_TOKEN=your_bot_token_here
   TELEGRAM_CHAT_ID=your_chat_id_here
   ```

3. Optionally adjust thresholds (0-100 range):
   ```
   CPU_THRESHOLD=85
   RAM_THRESHOLD=90
   DISK_THRESHOLD=95
   ```

## Usage

### Run Once (check and exit)
```bash
python app.py --once
```

### Run with Custom Interval
```bash
python app.py --interval 600  # Check every 10 minutes
```

### Full Monitoring Loop (default)
```bash
python app.py
```

Default interval: 300 seconds (5 minutes)

### Custom Top Processes Limit
```bash
python app.py --limit 5  # Show top 5 processes instead of 3
```

## Output

Reports are sent to your Telegram chat with HTML formatting including:
- OS detection and info
- CPU usage and temperature
- RAM usage with swap info
- Disk usage
- Network I/O sent/received
- System uptime
- Top CPU and RAM consuming processes
- GPU info (if available)
- Total process count

The report is also saved to `status.txt` locally, and logs are rotated in `log.txt`.

## Project Structure

```
pc_moniter/
├── app.py              # Main monitoring script
├── requirements.txt    # Python dependencies
├── .env.example        # Environment variables template
├── .env                # Your configuration (gitignored)
├── log.txt             # Rotating logs (gitignored)
├── status.txt          # Last status report (gitignored)
└── README.md           # This file
```

## Security

- `.env` is listed in `.gitignore` and should never be committed
- The Telegram bot token and chat ID are read from environment variables
- Thresholds are validated to be within 0-100 range at startup

## License

This project is open source. Feel free to modify and distribute.