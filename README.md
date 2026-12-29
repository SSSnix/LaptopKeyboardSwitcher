# ⌨️ KB-Switcher

A lightweight Windows utility for independently managing a laptop's built-in keyboard and touchpad. Designed for users who prefer working with an external keyboard and mouse.

## ✨ Features

### Keyboard control
- **Enable / Disable** — configure the built-in PS/2 keyboard driver through the Windows Registry.
- **Persistent configuration** — the selected setting is preserved across reboots.
- **Runtime status detection** — checks the actual `i8042prt` driver service state instead of assuming that a registry change has already taken effect.
- **External keyboard safety check** — detects external HID/USB keyboard interfaces using Windows Raw Input API.
- **Reboot notification** — informs the user when a restart is required to apply keyboard changes.

### Touchpad control
- **Independent switch** — enable or disable the touchpad without changing keyboard settings.
- **Windows PnP integration** — uses `Get-PnpDevice`, `Enable-PnpDevice` and `Disable-PnpDevice`.
- **Live status check** — reads the device's PnP problem code to distinguish enabled and disabled states.
- **Safety confirmation** — warns the user before disabling the touchpad.

> **Compatibility note:** The current touchpad implementation uses a device Instance ID configured for the developer's laptop. It is not yet a universal touchpad detection system. Automatic device discovery and broader hardware compatibility are planned.

### General
- **Modern UI** — compact interface built with CustomTkinter.
- **Localization** — English and Russian, selected using the Windows UI language.
- **Administrator privileges** — automatically requests elevation through Windows UAC.
- **Background operations** — potentially slow system operations run in background threads to keep the interface responsive.
- **No WMI dependency** — device enumeration uses Windows APIs and PowerShell PnP cmdlets.

## 🚀 How to Use

1. Download `KB-Switcher.exe` from the Releases section or build it from source.
2. Run the application. Windows will request administrator privileges.
3. Use the keyboard switch to enable or disable the built-in keyboard.
4. Use the touchpad switch to enable or disable the touchpad.
5. Restart Windows when prompted after changing the keyboard configuration.

**Important:**
- Keyboard driver configuration changes require a reboot to take effect.
- Touchpad PnP changes are normally applied immediately, without a reboot.
- Keep an external keyboard and mouse available before disabling built-in input devices.

## 🛠 Build from Source

### Requirements

- Windows 10 / Windows 11
- Python 3.10+
- Administrator privileges for device management

### Install dependencies

```powershell
python -m pip install -r requirements.txt
python -m pip install pyinstaller
```

### Build executable

```powershell
pyinstaller --noconfirm --onefile --windowed --name KB-Switcher KB_Switcher.py
```

The executable will be created in:

```text
dist/KB-Switcher.exe
```

## 📦 Dependencies

- `customtkinter` — graphical user interface.
- Python standard library:
  - `ctypes`
  - `winreg`
  - `subprocess`
  - `threading`
  - `tkinter`
  - `os`
  - `sys`

No `wmi` or `pywin32` packages are required.

## ⚠️ Important Notes

- Disabling the built-in keyboard changes the Windows `i8042prt` service startup configuration. It does not uninstall or delete the driver.
- The keyboard status shown by the application reflects the current driver service state, while the registry stores the configuration for startup.
- Touchpad compatibility depends on the device's PnP identification and driver implementation.
- Disabling the wrong PnP device can affect other hardware. The application should only target a verified touchpad device.
- Hardware support may vary between laptop manufacturers and models.

## 📄 License

See the repository's license file for usage and redistribution terms.