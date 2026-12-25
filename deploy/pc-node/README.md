# Project Y — Worker PC Node (`y_node.py`) Deployment Bundle

Target PC: **192.168.29.200:4710** (Windows desktop, static LAN IP via DHCP reservation)

## Files in This Bundle
- `y_node.py` — Silent background worker with constant-time (`hmac.compare_digest`) shared-secret auth and heartbeat.
- `tools.py` — Allowlisted local tool executor (no raw shell, Recycle-Bin-only moves, preview + confirmation).
- `config.example.json` — Template configuration (**never** commit `config.json` or real tokens).
- `start_y_node.ps1` — PowerShell launcher script targeting `192.168.29.200:4710`.

## Deployment Steps (Run on Desktop PC)

1. Copy this `pc-node/` folder to the desktop PC (e.g. `C:\project-y-node\`).
2. Copy `config.example.json` to `config.json` on the desktop PC.
3. **Generate a strong shared secret** (run on one machine and paste into **both** the Hub's and PC's `config.json` under `pc_node.token` — do NOT commit or log it):
   ```powershell
   python -c "import secrets; print(secrets.token_hex(32))"
   ```
4. **Router / DHCP reservation:** Reserve static LAN IP `192.168.29.200` for the desktop PC in your router settings.
5. **Windows Firewall rule (Private network only):** Run in an elevated PowerShell prompt on the desktop PC:
   ```powershell
   New-NetFirewallRule -DisplayName "Project Y Node (4710)" -Direction Inbound -Protocol TCP -LocalPort 4710 -Profile Private -Action Allow
   ```
6. **Start `y_node.py`:**
   ```powershell
   .\start_y_node.ps1
   ```
   Or run silently with no console window:
   ```powershell
   Start-Process pythonw -ArgumentList "y_node.py --host 0.0.0.0 --port 4710" -WorkingDirectory "C:\project-y-node"
   ```
7. **Verify from the Hub laptop:**
   ```powershell
   python C:\Projects\project-y\preflight.py
   ```
   Confirm `[PASS] pc_node_heartbeat` and that the `CHANGE-ME` token warning is gone.

## Auto-Start on Desktop PC Logon (Task Scheduler)
Run in PowerShell on the desktop PC (`C:\project-y-node\` adjusted to your folder):
```powershell
$action = New-ScheduledTaskAction -Execute "pythonw.exe" -Argument "y_node.py --host 0.0.0.0 --port 4710" -WorkingDirectory "C:\project-y-node"
$trigger = New-ScheduledTaskTrigger -AtLogOn
Register-ScheduledTask -TaskName "ProjectY-WorkerNode" -Action $action -Trigger $trigger -Description "Auto-start Project Y worker node silently at logon" -RunLevel Limited
```

## Secret Rotation Reminder
- Rotate `pc_node.token` immediately if you suspect exposure or whenever changing LAN networks.
- Keep `config.json` strictly in `.gitignore`; only `config.example.json` (with `"CHANGE-ME"`) is tracked in Git.
- Never place tokens in `viewer/`, screenshots, or logs.
